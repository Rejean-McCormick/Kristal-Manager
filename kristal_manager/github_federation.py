"""GitHub federation: v1 historic collections or v2 isolated Kristals.

Public repositories are read-only in this Manager path; private transfer and
continuity controls are unchanged.

Registry is operational metadata, never a host binding or a publication grant.
Network operations are explicit reads/clones; no Git push, fetch/reset of existing
clones, visibility changes, automatic node provisioning, or qualification.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

from .core import ManagerError
from .publication_stage import _canonical, _hash, prepare_private_collection
from .private_collection_sync import GITHUB, plan_private_sync, apply_private_sync
from .publication_continuity import assert_continuity

OWNER = 'Rejean-McCormick'
SOURCE = OWNER + '/kristal-public'
REVISION = 'e1ff7897d6db591e0bde1a3311ad34a5fd91d4d5'
FORMAT = 'koa.manager.github-federation-registry/1.0'
FORMAT_V2 = 'koa.manager.github-federation-registry/2.0'
SHA = re.compile(r'^sha256:[0-9a-f]{64}$')
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')
GROUPS = {
    'formal-sciences': 2, 'physical-sciences': 1, 'space-sciences': 2,
    'earth-sciences': 6, 'climate-water-risk': 7, 'life-sciences': 10,
    'health-sciences': 8, 'agriculture-food': 5, 'engineering-systems': 8,
    'industry-materials': 6, 'built-environment': 4, 'mobility-transport': 4,
    'digital-technologies': 6, 'social-sciences-education': 4,
    'economy-organizations': 5, 'law-governance': 4, 'public-powers': 7,
    'philosophy-knowledge': 3, 'arts-culture-communication': 6, 'history': 1,
    'religion-mythology': 2, 'games-sports': 2, 'koa': 2,
}
INDIVIDUAL = ('ai bible catho chemistry cybersecurity foodbrands historytech homecare '
              'hospital-ops humanbody k-monetary-system king-klown-media physics pi-theory '
              'policeops power-dynamics prime-numbers scolqc solarsystem vaticanops vehiclediag zoology').split()
REPOS = {**{'kristals-' + k: v for k, v in GROUPS.items()},
         **{'kristal-' + s: 1 for s in INDIVIDUAL}}
OID = re.compile(r'^[a-f0-9]{40}$')
SOURCE_FILE = Path(__file__).parent / 'reference/github_federation_source.json'


def fail(message):
    raise ManagerError(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def default_registry():
    base = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Kristal/github-federation'
    marker=base/'active-registry.json'
    if not marker.exists() and not marker.is_symlink():
        return base/'registry.json'
    # An explicit activation marker, not the existence of a v2 candidate, is
    # required for cutover. Invalid markers fail closed (no silent v1 fallback).
    marker=_safe(marker);_outside_git(marker)
    value=_read(marker)
    if (set(value)!={'format','registry','registry_digest'}
            or value.get('format')!='koa.manager.github-federation-active/1.0'
            or not isinstance(value.get('registry'),str)):
        fail('Pointeur de registre actif invalide')
    target=_safe(Path(value['registry']))
    if target!=_safe(base/'registry-v2.json'):
        fail('Pointeur de registre actif hors du chemin v2 attendu')
    data=load_registry(target)
    if data.get('format')!=FORMAT_V2 or data.get('registry_digest')!=value.get('registry_digest'):
        fail('Empreinte du registre v2 actif différente du pointeur')
    return target


def default_clones():
    # Checkout-relative default; explicit override for installed deployments.
    return Path(os.environ.get('KRISTAL_FEDERATION_CLONES', str(Path(__file__).resolve().parents[2] / 'Kristal-GitHub'))).expanduser()


def _link(p):
    if not p.exists() and not p.is_symlink():
        return False
    return p.is_symlink() or bool(getattr(p.lstat(), 'st_file_attributes', 0) &
                                 getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def _safe(path):
    p = Path(path).expanduser().absolute()
    if any(_link(x) for x in (p, *p.parents)):
        fail('Lien ou jonction interdite : ' + str(p))
    return p.resolve()


def _outside_git(path):
    if any((p / '.git').exists() for p in (path, *path.parents)):
        fail('Métadonnées/candidats à conserver hors des dépôts Git')


def _read(path):
    p = _safe(path)
    if not p.is_file() or p.stat().st_size > 16 * 1024 * 1024:
        fail('JSON absent ou trop volumineux : ' + str(p))
    def unique(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                fail('Clé JSON dupliquée dans le registre')
            result[key] = item
        return result
    value = json.loads(p.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
    if not isinstance(value, dict):
        fail('Objet JSON attendu : ' + str(p))
    return value


def _write_new(path, value):
    path = _safe(path)
    _outside_git(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Hard-link a fully written sibling atomically, without replacing any registry.
    # NTFS and standard Unix filesystems support this; otherwise fail closed.
    with tempfile.TemporaryDirectory(prefix='.registry-', dir=path.parent) as tmp:
        staged = Path(tmp) / 'registry.json'
        with staged.open('x', encoding='utf8') as f:
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.link(staged, path)


def _index_rows(index):
    rows = index.get('kristals')
    if (index.get('format') != 'kristal.github-collection-index/1.0'
            or not isinstance(rows, list) or type(index.get('count')) is not int
            or index['count'] != len(rows)):
        fail('Index de dépôt invalide')
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get('slug'), str) or r.get('path') != 'kristals/' + r['slug']:
            fail('Entrée d’index invalide')
    if rows != sorted(rows, key=lambda r: (r['slug'].encode(), r['path'].encode())):
        fail('Ordre des membres invalide')
    # Source/migration may have index notes, but the digest covers the canonical projection.
    if index.get('index_digest') != _hash(_canonical({'format': index['format'], 'kristals': rows})):
        fail('Empreinte d’index invalide')
    if len({r['slug'].casefold() for r in rows}) != len(rows):
        fail('Doublon de slug')
    return {r['slug']: r for r in rows}


def source():
    data = _read(SOURCE_FILE)
    if data.get('revision') != REVISION or data.get('repository') != SOURCE:
        fail('Ancre source inattendue')
    rows = _index_rows(data['index'])
    trees = data['member_trees']
    if len(rows) != 127 or set(rows) != set(trees) or any(not OID.fullmatch(x) for x in trees.values()):
        fail('Ancre source incomplète')
    return rows, trees


def _run(args, timeout=60):
    # Suppress interactive credential prompts. Never include credentials or full
    # remote output in errors. A failed network operation stops the whole batch.
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1',
               GH_HOST='github.com', GIT_OPTIONAL_LOCKS='0')
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR'):
        env.pop(key, None)
    try:
        result = subprocess.run(args, capture_output=True, encoding='utf8', errors='strict',
                                timeout=timeout, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise ManagerError('Commande indisponible ou résultat incertain : ' + args[0]) from exc
    if result.returncode:
        msg = result.stderr.lower()
        if 'rate limit' in msg or 'http 429' in msg:
            fail('GitHub a refusé la requête. File interrompue : respecter Retry-After et attendre au moins 1 h si limite secondaire. Aucun nouvel essai automatique.')
        if 'http 403' in msg:
            fail('GitHub HTTP 403 : file interrompue. Vérifier permissions et éventuel Retry-After avant de reprendre.')
        fail('Commande refusée : ' + ' '.join(args[:2]) + '. Vérifier accès, authentification et état local.')
    return result.stdout.strip()


def _git(p, *args):
    return _run(['git', '-C', str(p), *args])


def _remote(name, visibility):
    """Observe (never change) actual visibility and identity on GitHub."""
    if visibility not in ('private', 'public') or not isinstance(name, str) or not SLUG.fullmatch(name):
        fail('Nom ou visibilité de dépôt invalide')
    full = OWNER + '/' + name
    data = json.loads(_run(['gh', 'api', '--method', 'GET', 'repos/' + full, '--hostname', 'github.com']))
    if (str(data.get('full_name', '')).casefold() != full.casefold()
            or data.get('private') is not (visibility == 'private')
            or data.get('visibility') != visibility
            or data.get('default_branch') != 'main'):
        fail('Dépôt : visibilité, identité ou branche inattendue : ' + full)
    return data


def _private_remote(name):
    return _remote(name, 'private')


def registry_visibility(data, repository):
    """Read declared expectation, never a grant or proof of remote visibility."""
    if repository not in data.get('repositories', {}):
        fail('Dépôt hors registre : ' + str(repository))
    if data.get('format') == FORMAT:
        return 'private'
    if data.get('format') != FORMAT_V2:
        fail('Format de registre inconnu')
    value = data['repositories'][repository].get('visibility')
    if value not in ('public', 'private'):
        fail('Visibilité de registre invalide')
    return value


def _registry_remote(data, repository):
    visibility = registry_visibility(data, repository)
    return (_private_remote(repository) if visibility == 'private'
            else _remote(repository, visibility))


def require_private_route(data, repository):
    if registry_visibility(data, repository) != 'private':
        fail('Dépôt public : parcours privé interdit. Qualification et publication publique séparées requises : ' + repository)
    active_path=default_registry()
    if active_path.name!='registry-v2.json':
        if data.get('format')==FORMAT_V2:
            fail('Registre v2 candidat : activation explicite requise avant toute copie ou publication')
        return
    active=load_registry(active_path)
    if data.get('format')==FORMAT_V2:
        if data.get('registry_digest')!=active['registry_digest']:
            fail('Registre v2 non actif ou modifié')
        return
    # Do not resume work against retired grouped hosts. An autonomous v1
    # journal may resume only if its route remains the same private host with
    # the same identities in active v2 (notably the already-local K-Money SHA).
    old=data['repositories'][repository]['members']
    fresh=active['repositories'].get(repository,{}).get('members',{})
    if (not repository.startswith('kristal-') or len(old)!=1 or set(old)!=set(fresh)
            or any(old[s]['state_ref']!=fresh[s]['state_ref'] for s in old)
            or registry_visibility(active,repository)!='private'):
        fail('Route v1 retirée ou non privée dans le registre v2 actif : ' + repository)


def _remote_head(name):
    data = json.loads(_run(['gh', 'api', '--method', 'GET',
                            'repos/' + OWNER + '/' + name + '/git/ref/heads/main',
                            '--hostname', 'github.com']))
    oid = data.get('object', {}).get('sha', '')
    if data.get('ref') != 'refs/heads/main' or not OID.fullmatch(oid):
        fail('Révision distante invalide : ' + name)
    return oid


def _checkout(root, name):
    p = _safe(root / name)
    if not p.is_dir() or _git(p, 'rev-parse', '--is-bare-repository') != 'false':
        fail('Clone de travail absent : ' + name)
    if _safe(Path(_git(p, 'rev-parse', '--show-toplevel'))) != p:
        fail('Racine Git incorrecte : ' + name)
    for args in (('remote', 'get-url', 'origin'), ('remote', 'get-url', '--push', 'origin')):
        url = _git(p, *args)
        match = GITHUB.fullmatch(url)
        if not match or match.group(1).casefold() != (OWNER + '/' + name).casefold():
            fail('Origin incorrect : ' + name)
    if _git(p, 'branch', '--show-current') != 'main':
        fail('Branche locale main requise : ' + name)
    head = _git(p, 'rev-parse', 'HEAD')
    if not OID.fullmatch(head):
        fail('HEAD invalide')
    return p, head


def _committed(p, head):
    rows = _index_rows(json.loads(_git(p, 'show', head + ':kristals/index.json')))
    lines = _git(p, 'ls-tree', head + ':kristals').splitlines()
    trees = {}
    for line in lines:
        info, name = line.split('\t', 1)
        mode, typ, oid = info.split()
        if name == 'index.json' and typ == 'blob' and mode == '100644':
            continue
        if typ != 'tree' or not OID.fullmatch(oid) or name not in rows:
            fail('Membre Git non indexé : ' + name)
        trees[name] = oid
    if set(trees) != set(rows):
        fail('Membres Git et index différents')
    return rows, trees


def _expected_members(name, rows, all_rows):
    if len(rows) != REPOS[name] or not set(rows) <= set(all_rows):
        fail('Nombre ou identités de membres incorrects : ' + name)
    if name.startswith('kristal-') and set(rows) != {name[len('kristal-'):]}:
        fail('Identité du dépôt autonome incorrecte : ' + name)
    if name.startswith('kristals-') and set(rows) & set(INDIVIDUAL):
        fail('Kristal autonome dans une collection : ' + name)


def _v2_registry(data):
    """A v2 migration is a complete, bijective routing table for the same 127 IDs.
    Anchors are observed committed migration bytes, not stale 2026-archive trees.
    Registry integrity is distinct from proof that the real GitHub ACL is unchanged.
    """
    src, _ = source()
    expected = {'kristal-' + slug for slug in src}
    required = {'format','owner','source_repository','source_revision','created_at','remote_checked',
                'parent_registry_digest','repositories','registry_digest'}
    if (not isinstance(data, dict) or set(data) != required
            or data.get('format') != FORMAT_V2 or data.get('owner') != OWNER
            or data.get('source_repository') != SOURCE or data.get('source_revision') != REVISION
            or type(data.get('remote_checked')) is not bool or data.get('remote_checked') is not True
            or not isinstance(data.get('created_at'), str) or not data['created_at']
            or not isinstance(data.get('parent_registry_digest'), str)
            or not SHA.fullmatch(data['parent_registry_digest'])
            or not isinstance(data.get('repositories'), dict)
            or set(data['repositories']) != expected):
        fail('Registre individuel v2 incomplet ou incompatible')
    if data.get('registry_digest') != _hash(_canonical({k:v for k,v in data.items() if k!='registry_digest'})):
        fail('Empreinte du registre incorrecte')
    for name, record in data['repositories'].items():
        slug = name[len('kristal-'):]
        keys = {'baseline_commit','visibility','members'}
        if (not isinstance(record, dict) or not keys <= set(record)
                or set(record) - keys - {'provenance','categories'}
                or not isinstance(record.get('baseline_commit'), str)
                or not OID.fullmatch(record['baseline_commit'])
                or record.get('visibility') not in ('private','public')
                or not isinstance(record.get('members'),dict) or set(record['members']) != {slug}):
            fail('Route individuelle invalide : ' + name)
        member = record['members'][slug]
        if (not isinstance(member,dict) or set(member) != {'tree','state_ref','surface_digest'}
                or not isinstance(member.get('tree'),str) or not OID.fullmatch(member['tree'])
                or member.get('state_ref') != src[slug]['state_ref']
                or not isinstance(member.get('surface_digest'),str)
                or not SHA.fullmatch(member['surface_digest'])):
            fail('Identité ou ancre du membre invalide : ' + slug)
        if 'provenance' in record:
            prov = record['provenance']
            valid_sources = {OWNER+'/'+n for n in REPOS}
            if (not isinstance(prov,dict) or set(prov) != {'repository','commit'}
                    or not isinstance(prov.get('repository'),str) or prov['repository'] not in valid_sources
                    or not isinstance(prov.get('commit'),str) or not OID.fullmatch(prov['commit'])):
                fail('Provenance de migration invalide : ' + slug)
        if 'categories' in record:
            categories = record['categories']
            if (not isinstance(categories,list)
                    or not all(isinstance(c,str) and SLUG.fullmatch(c) for c in categories)
                    or categories != sorted(set(categories))):
                fail('Catégories invalides : ' + slug)
    return data


def _validate_registry(data):
    if data.get('format') == FORMAT_V2:
        return _v2_registry(data)
    src, trees = source()
    if (data.get('format') != FORMAT or data.get('source_repository') != SOURCE
            or data.get('source_revision') != REVISION or set(data.get('repositories', {})) != set(REPOS)):
        fail('Registre incompatible')
    if data.get('registry_digest') != _hash(_canonical({k: v for k, v in data.items() if k != 'registry_digest'})):
        fail('Empreinte du registre incorrecte')
    seen = set()
    for name, rec in data['repositories'].items():
        members = rec['members']
        _expected_members(name, members, src)
        if seen & set(members) or not OID.fullmatch(rec['baseline_commit']):
            fail('Registre ambigu')
        seen.update(members)
        for slug, item in members.items():
            if item != {'tree': trees[slug], 'state_ref': src[slug]['state_ref'],
                        'surface_digest': src[slug]['surface_digest']}:
                fail('Ancre de membre altérée : ' + slug)
    if seen != set(src):
        fail('Les 127 Kristals ne sont pas couverts')
    return data


def load_registry(path):
    return _validate_registry(_read(path))


def bootstrap(clones, registry, *, clone=False, progress=None, delay=3):
    """Verify exact baseline via committed bytes; only publish a local registry if complete.

    Explicit clone mode checks remote privacy and exact main commit; local-only
    registration can be done without API access but is distinctly labelled.
    Existing directories are never overwritten or fetched.
    """
    root, registry = _safe(clones), _safe(registry)
    _outside_git(root); _outside_git(registry)
    if registry.exists() or registry.is_relative_to(root) or root.is_relative_to(registry):
        fail('Registre existant ou emplacement non séparé des clones')
    if delay < 0:
        fail('Délai invalide')
    src, expected_trees = source()
    if clone:
        root.mkdir(parents=True, exist_ok=True)
    data = {'format': FORMAT, 'source_repository': SOURCE, 'source_revision': REVISION,
            'created_at': now(), 'remote_checked': clone, 'repositories': {}}
    seen = set()
    for i, name in enumerate(REPOS, 1):
        if progress:
            progress(f'{i}/45 : {name}')
        p = _safe(root / name)
        if clone:
            _private_remote(name)
            if not p.exists():
                # Clone into a temporary sibling first; never replace a user's work.
                with tempfile.TemporaryDirectory(prefix='.kristal-clone-', dir=root) as td:
                    new = Path(td) / name
                    _run(['git', '-c', 'core.hooksPath=' + os.devnull,
                          '-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential',
                          'clone', '--branch', 'main', '--single-branch', '--',
                          'https://github.com/' + OWNER + '/' + name + '.git', str(new)], timeout=900)
                    if p.exists():
                        fail('Destination apparue pendant le clonage : ' + name)
                    new.rename(p)
        p, head = _checkout(root, name)
        if _git(p, 'status', '--porcelain=v1', '--untracked-files=all'):
            fail('Clone modifié : ' + name)
        if clone and _remote_head(name) != head:
            fail('HEAD local différent du serveur : ' + name)
        rows, trees = _committed(p, head)
        _expected_members(name, rows, src)
        if seen & set(rows):
            fail('Slug présent dans plusieurs dépôts : ' + name)
        for slug, row in rows.items():
            if row != src[slug] or trees[slug] != expected_trees[slug]:
                fail('Révision initiale différente de la migration : ' + slug)
        seen.update(rows)
        data['repositories'][name] = {
            'baseline_commit': head, 'members': {s: {'tree': trees[s], 'state_ref': rows[s]['state_ref'],
            'surface_digest': rows[s]['surface_digest']} for s in rows}}
        if clone and i < len(REPOS):
            time.sleep(delay)
    data['registry_digest'] = _hash(_canonical(data))
    _validate_registry(data)
    _write_new(registry, data)
    return {'status': 'REGISTRY_CREATED', 'repositories': 45, 'kristals': 127,
            'remote_verified_at_bootstrap': clone, 'registry': str(registry), 'publication': False}


def route(registry, slugs):
    data = load_registry(registry)
    if not slugs or len(set(slugs)) != len(slugs):
        fail('Sélection explicite de slugs uniques requise')
    lookup = {s: n for n, r in data['repositories'].items() for s in r['members']}
    result = defaultdict(list)
    for slug in slugs:
        if slug not in lookup:
            fail('Kristal hors registre : ' + slug)
        result[lookup[slug]].append(slug)
    return {n: sorted(s) for n, s in sorted(result.items())}


def audit(clones, registry, *, remote=False, progress=None, delay=3):
    """Read committed state and current worktree status; never claim qualification."""
    data = load_registry(registry)
    root = _safe(clones)
    result = []
    for i, (name, rec) in enumerate(data['repositories'].items(), 1):
        if progress:
            progress(f"{i}/{len(data['repositories'])} : {name}")
        entry = {'repository': name, 'members': sorted(rec['members']), 'baseline': rec['baseline_commit'],
                 'qualification': 'NOT_EVALUATED', 'remote_visibility': 'NOT_CHECKED',
                 'registered_visibility': registry_visibility(data, name),
                 'categories': rec.get('categories', [name[9:]] if name.startswith('kristals-') else [])}
        try:
            p, head = _checkout(root, name)
            rows, trees = _committed(p, head)
            if set(rows) != set(rec['members']) or any(rows[s]['state_ref'] != rec['members'][s]['state_ref'] for s in rows):
                fail('Identité / routage modifié')
            entry.update(head=head, changed_members=[s for s in rows if trees[s] != rec['members'][s]['tree']
                or rows[s]['surface_digest'] != rec['members'][s]['surface_digest']],
                dirty=bool(_git(p, 'status', '--porcelain=v1', '--untracked-files=all')),
                bootstrap_files_present=all((p / f).is_file() for f in ('.kristal/node.json',
                    '.kristal/bindings/github.json', '.kristal/capabilities.json')))
            entry['status'] = 'BASELINE' if head == rec['baseline_commit'] else 'ADVANCED_OR_DIVERGED'
        except (ManagerError, OSError, ValueError, KeyError) as e:
            entry.update(status='BLOCKED', reason=str(e))
        if remote:
            # Stop the batch on any remote refusal, so rate limiting is respected.
            _registry_remote(data, name)
            remote_head = _remote_head(name)
            entry.update(remote_visibility=registry_visibility(data, name).upper()+'_CHECKED', remote_head=remote_head,
                         remote_matches_local=remote_head == entry.get('head'))
            if i < len(data['repositories']):
                time.sleep(delay)
        result.append(entry)
    return {'status': 'OBSERVATIONS_ONLY', 'repositories': result,
            'blocked': sum(r['status'] == 'BLOCKED' for r in result), 'publication': False}


def stage(registry, locals_root, kit, output, slugs, *, write=False):
    groups = route(registry, slugs)
    data = load_registry(registry)
    for name in groups:
        require_private_route(data, name)
    src_root, out = _safe(locals_root), _safe(output)
    _outside_git(out)
    if out.exists() or out.is_relative_to(src_root) or src_root.is_relative_to(out):
        fail('Nouveau dossier de candidats, hors sources et clones, requis')
    if not write:
        return {'status': 'ROUTING_PREVIEW', 'destinations': groups, 'publication': False}
    out.mkdir(parents=False, exist_ok=False)
    results = []
    for name, selected in groups.items():
        result = prepare_private_collection(locals_root=src_root, kit_script=kit,
                    output=out / name, slugs=selected, write_private=True)
        candidate_rows = _index_rows(_read(out / name / 'kristals/index.json'))
        registered = data['repositories'][name]['members']
        if set(candidate_rows) != set(selected) or any(candidate_rows[s]['state_ref'] != registered[s]['state_ref'] for s in selected):
            fail('Candidat conservé pour revue, mais identité incompatible : ' + name)
        results.append({'repository': name, 'slugs': selected, 'result': result})
    return {'status': 'PRIVATE_CANDIDATES_ONLY', 'results': results, 'publication': False}


def local_sync(registry, clones, candidate, repository, slugs, *, token=None, apply=False, allow_retire=False):
    """Use the existing validated transfer engine, with exact registered target.

    No bootstrap is synthesized. Existing node/capabilities/binding checks remain
    mandatory. Live visibility and main revision are checked before local apply.
    """
    groups = route(registry, slugs)
    if set(groups) != {repository}:
        fail('La sélection ne correspond pas à ce dépôt du registre')
    data = load_registry(registry)
    require_private_route(data, repository)
    root = _safe(clones)
    checkout, head = _checkout(root, repository)
    rows, _ = _committed(checkout, head)
    members = data['repositories'][repository]['members']
    if set(rows) != set(members) or any(rows[s]['state_ref'] != members[s]['state_ref'] for s in rows):
        fail('Le dépôt ne correspond plus au registre')
    candidate = _safe(candidate)
    for base in (checkout / 'kristals', checkout / '.kristal', candidate):
        _safe(base)
        for parent, dirs, files in os.walk(base, followlinks=False):
            for name in dirs + files:
                if _link(Path(parent) / name):
                    fail('Lien ou jonction interdit dans la surface ou les manifestes')
    full = OWNER + '/' + repository
    args = dict(candidate=candidate, checkout=checkout, slugs=slugs, expected_repository=full)
    plan = plan_private_sync(**args)
    for row in plan['_next_index']['kristals']:
        if row['state_ref'] != members[row['slug']]['state_ref']:
            fail('Changement d’identité state_ref interdit')
    if apply:
        if not token or token != plan['plan_token']:
            fail('Jeton de prévisualisation absent ou périmé')
        assert_continuity(plan['publication_continuity'])
        _private_remote(repository)
        if _remote_head(repository) != head:
            fail('HEAD distant différent : examiner avant la copie')
        result = apply_private_sync(**args, expected_token=token, allow_retire=allow_retire)
        result['remote_private_and_main_checked_before_copy'] = True
        return result
    plan.pop('_next_index', None)
    return plan


def add_parser(parser):
    parser.add_argument('--registry', type=Path, default=default_registry())
    parser.add_argument('--clones', type=Path, default=default_clones())
    sub = parser.add_subparsers(dest='federation_action', required=True)
    p = sub.add_parser('bootstrap', help='Créer un registre depuis les clones initiaux, sans push')
    p.add_argument('--clone', action='store_true', help='Autoriser lectures GitHub et clonage des dépôts manquants')
    p = sub.add_parser('status', help='Observer les clones et divergences')
    p.add_argument('--remote', action='store_true')
    p = sub.add_parser('route')
    p.add_argument('--slug', action='append', required=True)
    p = sub.add_parser('stage')
    p.add_argument('--slug', action='append', required=True)
    p.add_argument('--locals', type=Path, required=True)
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--write', action='store_true')
    p = sub.add_parser('sync-local')
    p.add_argument('--repository', required=True, help='Dépôt du registre chargé; contrôle strict lors du routage')
    p.add_argument('--candidate', type=Path, required=True)
    p.add_argument('--slug', action='append', required=True)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--plan-token')
    p.add_argument('--allow-retire-selected', action='store_true', help='Ancien paramètre conservé; ne déverrouille pas la continuité.')


def dispatch(args):
    import sys
    progress = lambda s: print(s, file=sys.stderr, flush=True)
    action = args.federation_action
    if action == 'bootstrap':
        return bootstrap(args.clones, args.registry, clone=args.clone, progress=progress)
    if action == 'status':
        return audit(args.clones, args.registry, remote=args.remote, progress=progress)
    if action == 'route':
        return route(args.registry, args.slug)
    if action == 'stage':
        return stage(args.registry, args.locals, args.kit, args.output, args.slug, write=args.write)
    return local_sync(args.registry, args.clones, args.candidate, args.repository, args.slug,
                      token=args.plan_token, apply=args.apply, allow_retire=args.allow_retire_selected)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    add_parser(p)
    try:
        result = dispatch(p.parse_args(argv))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 3 if result.get('blocked') else 0
    except (ManagerError, ValueError, OSError, KeyError) as exc:
        p.exit(2, 'ERREUR : ' + str(exc) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
