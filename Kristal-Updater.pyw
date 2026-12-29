# -*- coding: utf-8 -*-
"""Kristal Updater — Windows, Python 3.11+, Tkinter; Manager et Authoring Kit installés.
Double-cliquer ou lancer avec pythonw.exe. Consoles Windows cachées, activité détaillée. Les groupes et le routage proviennent du
registre privé vérifié. Aucun GitHub public, aucun push forcé ni qualification créée.
"""
from __future__ import annotations
"""Local-source helpers for Kristal Updater; no GitHub writes or GUI dependencies."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile

_SOURCE_MANIFEST = 'kristal.workspace.json'
_SOURCE_MAX_ENTRIES = 100_000
_SOURCE_MAX_BYTES = 4 * 1024**3
_SOURCE_SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')
_SOURCE_WIN_RESERVED = re.compile(r'^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)', re.I)


def _source_link(path):
    try:
        info = Path(path).lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def _source_safe_path(path):
    p = Path(path).expanduser().absolute()
    if any(_source_link(x) for x in (p, *p.parents)):
        raise ValueError('Lien symbolique ou jonction interdit : ' + str(p))
    return p.resolve()


def _source_json(path):
    p = _source_safe_path(path)
    if not p.is_file() or p.stat().st_size > 16 * 1024**2:
        raise ValueError('Manifeste absent ou trop volumineux : ' + str(p))
    with p.open(encoding='utf-8-sig') as f:
        doc = json.load(f)
    if not isinstance(doc, dict):
        raise ValueError('Manifeste JSON objet attendu : ' + str(p))
    return doc


def _source_identity(folder, slug, state_ref):
    info = _source_json(Path(folder) / _SOURCE_MANIFEST)
    if info.get('slug') != slug or info.get('state_ref') != state_ref:
        raise ValueError('Identité du workspace incompatible (slug/state_ref) : ' + str(folder))
    return info


def _source_no_git(path):
    if any((p / '.git').exists() or _source_link(p / '.git') for p in (path, *path.parents)):
        raise ValueError('Opération de remplacement interdite dans un checkout Git : ' + str(path))


def _source_safe_tree(path, *, reject_git=False):
    path = _source_safe_path(path)
    if not path.is_dir():
        raise ValueError('Dossier source absent : ' + str(path))
    if reject_git:
        _source_no_git(path)
    def onerror(exc):
        raise exc
    for parent, dirs, files in os.walk(path, followlinks=False, onerror=onerror):
        for name in dirs + files:
            p = Path(parent) / name
            if _source_link(p):
                raise ValueError('Lien symbolique ou jonction dans le workspace : ' + str(p))
            if reject_git and name.casefold() == '.git':
                raise ValueError('Checkout Git inclus dans le workspace : ' + str(p))
            mode = p.lstat().st_mode
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise ValueError('Type de fichier non autorisé : ' + str(p))
    return path


def list_entries(fed, registry, locals_root):
    """Registered exact routing, with local paths including duplicate-slug conflicts."""
    data = fed.load_registry(Path(registry))
    source_rows = fed.source()[0]
    entries = {}
    for repo, host in data['repositories'].items():
        categories = host.get('categories', []) if data.get('format') == 'koa.manager.github-federation-registry/2.0' else ([repo.removeprefix('kristals-')] if repo.startswith('kristals-') else [])
        group = categories[0] if categories else 'Autonomes'
        for slug, member in host['members'].items():
            entries[slug] = {'slug':slug, 'title':source_rows.get(slug, {}).get('title') or slug,
                             'group':group, 'categories':list(categories), 'repo':repo, 'visibility':fed.registry_visibility(data,repo), 'state_ref':member['state_ref'], 'paths':[]}
    root = _source_safe_path(locals_root)
    if not root.is_dir():
        raise ValueError('Racine locals introuvable : ' + str(root))
    for child in sorted(root.iterdir(), key=lambda p:p.name.casefold()):
        if not child.is_dir() or _source_link(child):
            continue
        manifest = child / _SOURCE_MANIFEST
        if not manifest.is_file() or _source_link(manifest):
            continue
        try:
            meta = _source_json(manifest)
        except (ValueError, OSError, UnicodeError):
            continue
        slug = meta.get('slug')
        if isinstance(slug, str) and slug in entries:
            entry = entries[slug]
            entry['paths'].append(child)
            entry['identity_ok'] = entry.get('identity_ok', True) and meta.get('state_ref') == entry['state_ref']
            if isinstance(meta.get('title'), str) and meta['title'].strip():
                entry['title'] = meta['title']
    return entries


def _source_zip_parts(name):
    if not name or '\\' in name or '\x00' in name or name.startswith('/'):
        raise ValueError('Chemin ZIP non autorisé : ' + repr(name))
    parts = name.rstrip('/').split('/')
    for part in parts:
        if (not part or part in {'.', '..'} or part[-1] in ' .'
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or _SOURCE_WIN_RESERVED.match(part)
                or part.casefold() == '.git'):
            raise ValueError('Chemin ZIP non autorisé : ' + repr(name))
    return parts


def _source_extract_zip(archive, destination):
    """Extract a complete single-top-folder ZIP; Windows-safe names and file types."""
    archive = _source_safe_path(archive)
    if not archive.is_file():
        raise ValueError('ZIP source absent : ' + str(archive))
    destination = _source_safe_path(destination)
    if not destination.is_dir() or any(destination.iterdir()):
        raise ValueError('Dossier temporaire non vide')
    with zipfile.ZipFile(archive, 'r') as zf:
        infos = zf.infolist()
        if not infos or len(infos) > _SOURCE_MAX_ENTRIES or sum(i.file_size for i in infos) > _SOURCE_MAX_BYTES:
            raise ValueError('ZIP vide ou limite de sécurité dépassée')
        roots = set()
        paths = {}  # Windows case-insensitive identity including implicit parent dirs
        explicit = set()
        planned = []
        for info in infos:
            if info.orig_filename != info.filename:
                raise ValueError('Nom ZIP tronqué ou contenant NUL')
            parts = _source_zip_parts(info.filename)
            roots.add(parts[0])
            mode = (info.external_attr >> 16) & 0xffff
            kind = stat.S_IFMT(mode) if info.create_system == 3 else 0
            directory = info.is_dir()
            if kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG) or info.external_attr & 0x400:
                raise ValueError('Lien, jonction ou type ZIP interdit : ' + info.filename)
            if info.flag_bits & 1:
                raise ValueError('ZIP chiffré non pris en charge')
            if not directory and len(parts) < 2:
                raise ValueError('Le ZIP doit contenir un seul dossier racine complet')
            for i in range(1, len(parts) + 1):
                raw = '/'.join(parts[:i]); key = raw.casefold()
                is_dir = i < len(parts) or directory
                prev = paths.get(key)
                if prev is not None and prev != (raw, is_dir):
                    raise ValueError('Collision ZIP de casse ou fichier/dossier : ' + raw)
                paths[key] = (raw, is_dir)
            final = '/'.join(parts)
            if final in explicit:
                raise ValueError('Entrée ZIP dupliquée : ' + final)
            explicit.add(final)
            planned.append((info, parts, directory))
        if len(roots) != 1:
            raise ValueError('Le ZIP doit contenir exactement un dossier racine')
        # Extract manually rather than trusting archive paths or metadata attributes.
        for info, parts, directory in planned:
            target = destination.joinpath(*parts)
            if directory:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with zf.open(info, 'r') as src, target.open('xb') as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > info.file_size:
                        raise ValueError('Taille ZIP incohérente : ' + info.filename)
                    dst.write(chunk)
            if count != info.file_size:
                raise ValueError('Fichier ZIP incomplet : ' + info.filename)
        folder = destination / next(iter(roots))
        _source_safe_tree(folder, reject_git=True)
        return folder


def _source_tree_fingerprint(folder):
    """Fingerprint every regular file, plus directory names, for full-backup verification."""
    rows = {}
    for p in sorted(folder.rglob('*'), key=lambda x:x.relative_to(folder).as_posix()):
        rel = p.relative_to(folder).as_posix()
        if _source_link(p):
            raise ValueError('Lien apparu pendant sauvegarde : ' + str(p))
        if p.is_dir():
            rows[rel] = None
        elif p.is_file():
            h = hashlib.sha256()
            with p.open('rb') as f:
                for chunk in iter(lambda:f.read(1024*1024), b''):
                    h.update(chunk)
            rows[rel] = h.hexdigest()
        else:
            raise ValueError('Entrée non sauvegardable : ' + str(p))
    return rows


def _source_backup(folder, run_dir, label, log):
    run_dir = _source_safe_path(run_dir)
    folder = _source_safe_tree(folder, reject_git=True)
    if run_dir == folder.parent or run_dir.is_relative_to(folder.parent) or folder.parent.is_relative_to(run_dir):
        raise ValueError('Le dossier de travail doit être distinct de la racine locals')
    _source_no_git(run_dir)
    root = _source_safe_path(run_dir / 'source-backups')
    root.mkdir(parents=True, exist_ok=True)
    backup = root / (f'{label}-{uuid.uuid4().hex[:10]}' )
    expected = _source_tree_fingerprint(folder)
    shutil.copytree(folder, backup, symlinks=False)
    if _source_tree_fingerprint(backup) != expected or _source_tree_fingerprint(folder) != expected:
        raise ValueError('Sauvegarde ou source modifiée pendant copie ; arrêt : ' + str(backup))
    log('Sauvegarde locale vérifiée : ' + str(backup))
    return backup


def _source_commit_swap(temp, incoming, target, backup, expected_slug, expected_state_ref, log):
    """Atomic same-volume swap. Never erase external concurrent data or original on error."""
    old = temp / 'previous'
    installed = False
    moved = False
    try:
        if backup is not None:
            os.replace(target, old)
            moved = True
            if _source_tree_fingerprint(old) != _source_tree_fingerprint(backup):
                raise ValueError('La source a changé après sauvegarde ; remplacement annulé')
        if target.exists() or _source_link(target):
            raise ValueError('Dossier destination créé ou modifié par un autre processus')
        os.replace(incoming, target)
        installed = True
        _source_identity(target, expected_slug, expected_state_ref)
        return
    except Exception:
        if installed and target.exists():
            os.replace(target, temp / 'failed-incoming')
        if moved and old.exists():
            if target.exists() or _source_link(target):
                log('ARRÊT : destination occupée ; ancien workspace intact dans ' + str(old))
            else:
                os.replace(old, target)
        raise


def replace_from_zip(archive, target_folder, expected_slug, expected_state_ref, run_dir, log):
    """Replace only exact workspace; preserve old tree outside locals, restore on failed swap."""
    if not isinstance(expected_slug, str) or not _SOURCE_SLUG.fullmatch(expected_slug) or not expected_state_ref:
        raise ValueError('Identité de remplacement non vérifiée')
    target = _source_safe_path(target_folder)
    run_dir = _source_safe_path(run_dir)
    _source_no_git(target)
    _source_no_git(run_dir)
    if not target.parent.is_dir() or target == target.parent:
        raise ValueError('Racine locals absente')
    if run_dir == target.parent or run_dir.is_relative_to(target.parent) or target.parent.is_relative_to(run_dir):
        raise ValueError('Le dossier de travail doit être distinct de locals')
    # Stage and old-directory swap on the SAME volume as locals for atomic directory renames.
    temp = Path(tempfile.mkdtemp(prefix='.kristal-update-', dir=target.parent.parent))
    success = False
    backup = None
    try:
        incoming = temp / 'incoming'; incoming.mkdir()
        extracted = _source_extract_zip(archive, incoming)
        _source_identity(extracted, expected_slug, expected_state_ref)
        if target.exists():
            _source_identity(target, expected_slug, expected_state_ref)
            backup = _source_backup(target, run_dir, expected_slug + '-before-zip', log)
        _source_commit_swap(temp, extracted, target, backup, expected_slug, expected_state_ref, log)
        success = True
        log('Workspace remplacé : ' + str(target))
        return backup
    finally:
        if not success and (temp/'previous').exists():
            # Never discard the original if restoration was obstructed.
            log('ARRÊT : ancien workspace récupérable dans ' + str(temp/'previous'))
        else:
            shutil.rmtree(temp, ignore_errors=True)


def _source_kit_command(kit, folder, command, *args):
    executable = Path(sys.executable)
    if executable.name.casefold() == 'pythonw.exe' and executable.with_name('python.exe').is_file():
        executable = executable.with_name('python.exe')
    env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1')
    return subprocess.run([str(executable), '-B', str(kit), command, str(folder), *args],
                          cwd=str(kit.parent), stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding='utf-8', errors='replace', env=env,
                          timeout=900, check=False, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def _source_kit_check(kit, folder, log):
    p = _source_kit_command(kit, folder, 'check')
    if p.returncode:
        raise ValueError('Authoring Kit check refusé : ' + (p.stderr or p.stdout)[-2000:])
    log('Authoring Kit check : OK')


def _source_ready(kit, folder):
    p = _source_kit_command(kit, folder, 'read-surface', '--compact')
    if p.returncode:
        raise ValueError('Authoring Kit read-surface indisponible : ' + (p.stderr or p.stdout)[-1200:])
    try:
        doc = json.loads(p.stdout)
    except ValueError as e:
        raise ValueError('Authoring Kit read-surface n’a pas retourné de JSON') from e
    if not isinstance(doc, dict) or doc.get('format') not in ('kristal.github-read-surface/1.0','kristal.github-private-read-surface/1.0'):
        raise ValueError('Format read-surface inconnu')
    return doc


def _source_audit(kit, folder):
    p = _source_kit_command(kit, folder, 'audit-discovery', '--compact')
    if p.returncode:
        raise ValueError('Authoring Kit audit-discovery indisponible : ' + (p.stderr or p.stdout)[-1200:])
    doc = json.loads(p.stdout)
    if not isinstance(doc, dict) or doc.get('format') != 'kristal.discovery-audit/1.0':
        raise ValueError('Format audit-discovery inconnu')
    return doc


def validate_workspace(manager_root, kit, folder, run_dir, log):
    """Validate/rebuild a source when freshness demands it. Record real official V9 evidence."""
    folder = _source_safe_tree(folder, reject_git=True)
    kit = _source_safe_path(kit)
    manager_root = _source_safe_path(manager_root)
    run_dir = _source_safe_path(run_dir)
    if not kit.is_file() or kit.name != 'kristal.py' or kit.is_relative_to(folder):
        raise ValueError('Sélectionner tools/kristal.py du Kit de confiance, extérieur au workspace')
    if run_dir == folder.parent or run_dir.is_relative_to(folder.parent) or folder.parent.is_relative_to(run_dir):
        raise ValueError('Dossier de travail hors locals obligatoire')
    meta = _source_json(folder / _SOURCE_MANIFEST)
    slug = meta.get('slug')
    if not isinstance(slug, str) or not _SOURCE_SLUG.fullmatch(slug) or not meta.get('state_ref'):
        raise ValueError('Manifest slug/state_ref invalide')
    _source_kit_check(kit, folder, log)
    # A ready/fresh discovery is NOT proof that a previously built state was derived
    # from the current canon. Rebuild in a private same-volume copy, and swap only
    # if deterministic output differs. The current source is not touched on build failure.
    initial = _source_tree_fingerprint(folder)
    temp = Path(tempfile.mkdtemp(prefix='.kristal-build-', dir=folder.parent.parent))
    success = False
    try:
        work = temp / 'incoming' / folder.name
        shutil.copytree(folder, work, symlinks=False)
        if _source_tree_fingerprint(work) != initial or _source_tree_fingerprint(folder) != initial:
            raise ValueError('La source a changé pendant la préparation du build')
        log('Vérification du build V9 sur copie privée : ' + slug)
        flags = []  # respecter strictement le profil portable_ai déclaré par le workspace
        process = _source_kit_command(kit, work, 'build-v9', *flags)
        if process.returncode:
            raise ValueError('Build V9 refusé ; workspace original intact.\n' + (process.stderr or process.stdout)[-1500:])
        _source_kit_check(kit, work, log)
        surface = _source_ready(kit, work)
        audit = _source_audit(kit, work)
        if surface.get('ready') is not True:
            raise ValueError('Surface de lecture non prête : ' + '; '.join(str(x) for x in surface.get('errors', [])[:5]))
        if audit.get('status') != 'fresh':
            raise ValueError('Discovery incomplète, périmée ou invalide après reconstruction')
        if surface.get('slug') != slug or surface.get('state_ref') != meta['state_ref']:
            raise ValueError('Surface de lecture incompatible avec l’identité locale')
        after_build = _source_tree_fingerprint(work)
        if _source_tree_fingerprint(folder) != initial:
            raise ValueError('La source a changé pendant le build ; aucun remplacement')
        if after_build != initial:
            backup = _source_backup(folder, run_dir, slug + '-before-build', log)
            if _source_tree_fingerprint(backup) != initial:
                raise ValueError('La source a changé avant le remplacement du build')
            _source_commit_swap(temp, work, folder, backup, slug, meta['state_ref'], log)
            log('Build régénéré installé : ' + str(folder))
        else:
            log('Build déjà identique ; aucune réécriture locale.')
        success = True
    finally:
        if not success and (temp/'previous').exists():
            log('ARRÊT : ancien workspace récupérable dans ' + str(temp/'previous'))
        else:
            shutil.rmtree(temp, ignore_errors=True)
    log('Surface de lecture et discovery OK : ' + slug)
    # Manager may already have been imported by the launcher; use its actual diagnostic API.
    if str(manager_root) not in sys.path:
        sys.path.insert(0, str(manager_root))
    from kristal_manager.diagnostics_batch import applicable_v9
    from kristal_manager.diag_bridge import run_official_diagnostic
    from kristal_manager.central_store import record_diagnostic
    if not applicable_v9(folder):
        result = {'verdict':'NOT_APPLICABLE', 'profile':'V9-State-Reader',
                  'process_status':'NOT_EXECUTED', 'qualification':'NOT_ESTABLISHED',
                  'reason':'No recognized V9 state; this is not a PASS.'}
    else:
        result = run_official_diagnostic(folder, output_root=run_dir/'diagnostics', profile='V9-State-Reader')
    evidence = run_dir / 'diagnostics'; evidence.mkdir(parents=True, exist_ok=True)
    report = evidence / (slug + '-' + uuid.uuid4().hex[:10] + '.json')
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str)+'\n', encoding='utf8')
    record_diagnostic(folder, result)
    verdict = result.get('verdict')
    log(f'KristalDiag {slug} : {verdict}; preuve {report}')
    log('  profil='+str(result.get('profile','V9-State-Reader'))+' | processus='+str(result.get('process_status','?'))+' | sortie='+str(result.get('returncode','?'))+' | source modifiée='+str(result.get('input_changed_during_run','?')))
    for k in ('stdout_excerpt','stderr_excerpt'):
        if result.get(k) and isinstance(result[k],str):
            for line in result[k][-1600:].splitlines()[-12:]:log('  '+k+' : '+line)
    if verdict == 'NOT_APPLICABLE':
        # No V9 observation is fabricated as a PASS. Kit readiness is still required above.
        return result
    if (verdict != 'PASS' or result.get('process_status') != 'EXECUTED_EXIT_0'
            or result.get('returncode') != 0 or result.get('input_changed_during_run') is not False):
        raise ValueError('Diagnostic non concluant, échec ou mutation : ' + str(report))
    return result

# --- Synchronisation Git privée et publication explicitement approuvée ---
# Ces fonctions s'appuient sur les contrats du Manager installé. Elles ne
# constituent pas un qualificateur indépendant ni une autorité de publication.
import hashlib as _up_hashlib
import json as _up_json
import os as _up_os
from pathlib import Path as _UpPath
import subprocess as _up_subprocess
import tempfile as _up_tempfile


def _up_require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _up_git(checkout, *args, timeout=90):
    """Git explicite, non interactif, sans shell; ne journalise pas de secrets."""
    env = dict(_up_os.environ, GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1')
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
                'GIT_CONFIG_COUNT', 'GIT_CONFIG_PARAMETERS'):
        env.pop(key, None)
    try:
        result = _up_subprocess.run(['git', '-C', str(checkout), *args],
            capture_output=True, check=False, env=env, timeout=timeout,
            creationflags=getattr(_up_subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, _up_subprocess.TimeoutExpired) as exc:
        raise RuntimeError('Git indisponible ou résultat incertain : vérifier avant de reprendre; aucun nouvel essai automatique.') from exc
    if result.returncode != 0:
        raise RuntimeError('Git a refusé une opération (' + args[0] + '); inspecter le dépôt avant de reprendre. Aucune réinitialisation ni relance automatique.')
    return result.stdout


def _up_text(checkout, *args):
    return _up_git(checkout, *args).decode('utf-8', 'strict').strip()


def _up_zpaths(data):
    if not data:
        return []
    _up_require(data.endswith(b'\0'), 'Sortie Git inattendue (liste de chemins).')
    return [p.decode('utf-8', 'strict') for p in data[:-1].split(b'\0')]


def _up_status(checkout):
    entries = _up_zpaths(_up_git(checkout, 'status', '--porcelain=v1', '-z',
                               '--untracked-files=all', '--no-renames'))
    status = {}
    for line in entries:
        _up_require(len(line) > 3 and line[2] == ' ', 'État Git ambigu.')
        kind, name = line[:2], line[3:]
        _up_require(name not in status, 'Chemin Git dupliqué.')
        status[name] = kind
    return status


def _up_changed(checkout, before, after):
    return set(_up_zpaths(_up_git(checkout, 'diff', '--name-only', '-z',
                                 '--no-renames', before, after, '--')))


def _up_blob(path):
    """Git SHA-1 du contenu exact, sans filtres ni normalisation de fins de ligne."""
    size = path.stat().st_size
    h = _up_hashlib.sha1()
    h.update(('blob ' + str(size) + '\x00').encode('ascii'))
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def _up_tree_files(checkout, tree, paths):
    result = {}
    raw = _up_git(checkout, 'ls-tree', '-r', '-z', tree, '--', *paths)
    for entry in _up_zpaths(raw):
        meta, path = entry.split('\t', 1)
        mode, kind, oid = meta.split(' ')
        _up_require(kind == 'blob' and mode in ('100644', '100755'),
                    'Objet Git non régulier dans la surface sélectionnée.')
        _up_require(path not in result, 'Entrée Git dupliquée.')
        result[path] = oid
    return result


def _up_scope(slugs, plan):
    from kristal_manager.private_collection_sync import _rel
    selected = sorted(slugs)
    _up_require(bool(selected) and len(set(selected)) == len(selected),
                'Sélection de Kristals invalide.')
    _up_require(plan.get('slugs') == selected and isinstance(plan.get('projects'), list),
                'Le plan ne correspond pas aux Kristals sélectionnés.')
    _up_require(sorted(p.get('slug') for p in plan['projects']) == selected,
                'Les projets du plan ne correspondent pas aux Kristals sélectionnés.')
    paths = {'kristals/index.json'}
    retired = 0
    for project in plan['projects']:
        slug = project['slug']
        _rel(slug)
        _up_require('/' not in slug, 'Slug invalide.')
        for key in ('copy_or_update', 'retire_selected_only'):
            _up_require(isinstance(project.get(key), list), 'Liste de fichiers du plan invalide.')
            for rel in project[key]:
                path = 'kristals/' + slug + '/' + _rel(rel).as_posix()
                _up_require(path not in paths, 'Chemin de plan dupliqué.')
                paths.add(path)
                if key == 'retire_selected_only':
                    retired += 1
    _up_require(retired == plan.get('retire_count'), 'Nombre de retraits incohérent.')
    return paths


def _up_scope_paths(slugs):
    return ['kristals/index.json', *('kristals/' + s for s in sorted(slugs))]


def _up_read_receipt(checkout, receipt_path, slugs, parent, plan_token=None):
    from kristal_manager.private_collection_sync import _files, _sha, _validate_collection
    receipt_path = _UpPath(receipt_path).resolve(strict=True)
    expected_root = (checkout.parent / 'KRISTAL-PRIVATE-SYNC-BACKUPS').resolve()
    _up_require(receipt_path.parent.parent == expected_root and receipt_path.name == 'receipt.json',
                'Reçu de copie hors de l’emplacement de sauvegarde Manager attendu.')
    data = _up_json.loads(receipt_path.read_text(encoding='utf-8'))
    _up_require(data.get('format') == 'kristal.private-local-sync-receipt/1.0'
                and data.get('status') == 'COPIED_LOCAL_ONLY'
                and _UpPath(data['checkout']).resolve() == checkout
                and data.get('slugs') == sorted(slugs)
                and data.get('git_head_before') == parent,
                'Reçu de copie incohérent avec le clone, les slugs ou le HEAD de base.')
    if plan_token is not None:
        _up_require(plan_token == data.get('plan_token'), 'Reçu hors plan autorisé.')
    _up_require(not (receipt_path.parent / 'RESTORED').exists(), 'Cette copie a été restaurée.')
    index = _validate_collection(checkout)
    _up_require(index.get('index_digest') == data.get('index_digest')
                and _sha(checkout / 'kristals/index.json') == data.get('new_index_sha256'),
                'L’index a changé après la copie.')
    member_hashes = data.get('members_sha256')
    _up_require(isinstance(member_hashes, dict) and set(member_hashes) == set(slugs),
                'Périmètre de hachage du reçu invalide.')
    for slug, hashes in member_hashes.items():
        folder = checkout / 'kristals' / slug
        _up_require(isinstance(hashes, dict) and _files(folder) == set(hashes),
                    'Le contenu du membre a changé après la copie : ' + slug)
        _up_require(all(_sha(folder / path) == sha for path, sha in hashes.items()),
                    'Empreinte du membre modifiée après la copie : ' + slug)
    return data


def _up_validate_tree(fed, checkout, tree, parent, slugs, receipt):
    """Comparer l'arbre Git aux octets validés et contrôler les membres voisins."""
    expected = {'kristals/index.json': _up_blob(checkout / 'kristals/index.json')}
    for slug, hashes in receipt['members_sha256'].items():
        for rel in hashes:
            path = 'kristals/' + slug + '/' + rel
            expected[path] = _up_blob(checkout / path)
    actual = _up_tree_files(checkout, tree, _up_scope_paths(slugs))
    _up_require(expected == actual,
        'Les octets Git diffèrent de la surface validée (filtre/CRLF ou fichier ignoré). Publication bloquée.')
    old_rows, old_trees = fed._committed(checkout, parent)
    new_rows, new_trees = fed._committed(checkout, tree)
    _up_require(set(old_rows) == set(new_rows), 'Un membre a été ajouté ou retiré hors contrat.')
    for slug in old_rows:
        _up_require(old_rows[slug]['state_ref'] == new_rows[slug]['state_ref'],
                    'Identité du membre altérée : ' + slug)
        if slug not in slugs:
            _up_require(old_rows[slug] == new_rows[slug] and old_trees[slug] == new_trees[slug],
                        'Un membre voisin a changé hors sélection : ' + slug)


def preflight_repo(fed, clones, repo, members_of_registry, log):
    """Vérifier le clone exact, son ancre de routage et la destination privée."""
    from kristal_manager.private_collection_sync import _private_checkout, _validate_collection
    _up_require(repo in fed.REPOS and isinstance(members_of_registry, dict), 'Dépôt hors registre.')
    checkout, head = fed._checkout(fed._safe(clones), repo)
    _up_require(not _up_status(checkout), 'Clone non propre : ' + repo)
    bootstrap_head, _ = _private_checkout(checkout, expected_repository=fed.OWNER + '/' + repo)
    _up_require(head == bootstrap_head, 'HEAD modifié pendant la vérification Bootstrap.')
    rows, _ = fed._committed(checkout, head)
    _up_require(set(rows) == set(members_of_registry) and
                all(rows[s]['state_ref'] == members_of_registry[s]['state_ref'] for s in rows),
                'Identités ou routage du dépôt différents du registre.')
    _validate_collection(checkout)
    fed._private_remote(repo)
    _up_require(fed._remote_head(repo) == head, 'HEAD distant et local divergent : ' + repo)
    _up_require(fed._checkout(fed._safe(clones), repo)[1] == head and not _up_status(checkout),
                'Clone modifié pendant la vérification.')
    if log:
        log('Précontrôles privés, Bootstrap et base distante vérifiés : ' + repo + ' @ ' + head[:12])
    return {'checkout': str(checkout), 'path': str(checkout), 'head': head, 'repo': repo}


def apply_and_commit(fed, registry, clones, candidate, repo, slugs, plan, allow_retire, log):
    """Appliquer le plan Manager puis créer le commit local strictement borné."""
    selected = sorted(slugs)
    allowed = _up_scope(selected, plan)
    _up_require(bool(plan.get('plan_token')), 'Aucun jeton de plan.')
    _up_require(not plan.get('retire_count') or allow_retire, 'Retraits non autorisés.')
    registered = fed.load_registry(registry)['repositories'][repo]['members']
    base = preflight_repo(fed, clones, repo, registered, log)
    checkout = _UpPath(base['checkout'])
    parent = base['head']
    # Vérifier que Git connaît l'identité de l'opérateur avant de toucher le clone.
    _up_text(checkout, 'var', 'GIT_AUTHOR_IDENT')
    _up_text(checkout, 'var', 'GIT_COMMITTER_IDENT')
    preview = fed.local_sync(registry, clones, candidate, repo, selected)
    _up_require(preview.get('plan_token') == plan['plan_token'] and
                _up_scope(selected, preview) == allowed, 'Plan de copie périmé ou modifié.')
    outcome = fed.local_sync(registry, clones, candidate, repo, selected,
                            token=plan['plan_token'], apply=True, allow_retire=allow_retire)
    _up_require(outcome.get('status') == 'COPIED_LOCAL_ONLY' and
                outcome.get('remote_private_and_main_checked_before_copy') is True,
                'Résultat inattendu de la synchronisation Manager.')
    receipt_path = outcome['backup_receipt']
    if log:
        log('Copie locale avec sauvegarde : ' + repo + ' ; reçu : ' + receipt_path)
    receipt = _up_read_receipt(checkout, receipt_path, selected, parent, plan['plan_token'])
    _up_require(fed._checkout(fed._safe(clones), repo)[1] == parent,
                'HEAD avancé pendant la copie. Conserver le reçu et examiner.')
    current_status = _up_status(checkout)
    _up_require(set(current_status) <= allowed and
                all(kind[0] in (' ', '?') and kind not in ('!!', ' ?')
                    and kind[1] in ('M', 'D', '?') for kind in current_status.values()),
                'Modifications inattendues ou déjà indexées. Aucun commit; examiner le clone et son reçu.')
    record = {'repo': repo, 'path': str(checkout), 'checkout': str(checkout),
              'parent': parent, 'commit': None, 'slugs': selected,
              'changed_paths': [], 'paths': [], 'receipt': receipt_path,
              'backup_receipt': receipt_path, 'plan_token': plan['plan_token'],
              'status': 'NO_CHANGES', 'no_changes': True}
    if not current_status:
        _up_validate_tree(fed, checkout, parent, parent, selected, receipt)
        if log:
            log('Aucun changement Git pour ' + repo + ' ; aucun commit ni push requis.')
        return record
    scope = _up_scope_paths(selected)
    # Ne jamais indexer au-delà des surfaces et de l'index exacts.
    # Éviter une conversion implicite CRLF provenant de la configuration générale;
    # les attributs/filtres restants sont contrôlés par le SHA de chaque blob.
    _up_git(checkout, '-c', 'core.autocrlf=false', 'add', '-A', '--', *scope)
    staged = set(_up_zpaths(_up_git(checkout, 'diff', '--cached', '--name-only',
                                  '--no-renames', '-z', '--')))
    _up_require(staged and staged <= allowed and staged == set(current_status),
                'L’index Git diffère du plan vérifié. Examiner manuellement avant toute publication.')
    tree = _up_text(checkout, 'write-tree')
    _up_validate_tree(fed, checkout, tree, parent, selected, receipt)
    _up_require(_up_changed(checkout, parent, tree) == staged,
                'Arbre Git préparé différent de la liste exacte des modifications.')
    staged_status = _up_status(checkout)
    _up_require(set(staged_status) == staged and all(x[1] == ' ' for x in staged_status.values()),
                'Le clone a changé après la préparation de l’index.')
    _up_require(fed._checkout(fed._safe(clones), repo)[1] == parent,
                'HEAD a changé avant le commit.')
    # Respecter les hooks de l'opérateur; tout arbre modifié par un hook arrête le parcours.
    _up_git(checkout, 'commit', '-m', 'Update reviewed Kristals: ' + ', '.join(selected), timeout=180)
    commit = fed._checkout(fed._safe(clones), repo)[1]
    _up_require(commit != parent and _up_text(checkout, 'rev-parse', commit + '^{tree}') == tree and
                _up_text(checkout, 'rev-list', '--parents', '-n', '1', commit).split() == [commit, parent] and
                not _up_status(checkout), 'Commit local différent de l’arbre approuvé. Aucun push automatique.')
    _up_require(_up_changed(checkout, parent, commit) == staged,
                'Chemins du commit différents du plan approuvé.')
    _up_validate_tree(fed, checkout, commit, parent, selected, receipt)
    record.update(status='LOCAL_COMMIT_PREPARED', no_changes=False, commit=commit,
                  changed_paths=sorted(staged), paths=sorted(staged))
    if log:
        log('Commit local uniquement : ' + repo + ' @ ' + commit + ' ; autorisation externe requise avant push.')
    return record


def publish_exact(fed, clones, commit_record, expected_request_digest, log, *, registry, owner_confirmation, before_push, protected_roots):
    """Revalider l'autorisation privée du propriétaire, les octets et le SHA exact."""
    from kristal_manager.private_owner_gate import verify_request
    _up_require(isinstance(expected_request_digest,str) and expected_request_digest.startswith('sha256:'),
                'Demande de publication exacte absente.')
    _up_require(commit_record.get('status') == 'LOCAL_COMMIT_PREPARED', 'Aucun nouveau commit préparé.')
    repo = commit_record['repo']
    parent, commit = commit_record['parent'], commit_record['commit']
    slugs = commit_record['slugs']
    checkout, current_head = fed._checkout(fed._safe(clones), repo)
    _up_require(checkout == _UpPath(commit_record['path']).resolve() and current_head == commit
                and fed.OID.fullmatch(commit) and fed.OID.fullmatch(parent), 'Clone ou SHA approuvé différent.')
    _up_require(not _up_status(checkout), 'Clone modifié après le commit approuvé.')
    _up_require(_up_text(checkout, 'rev-list', '--parents', '-n', '1', commit).split() == [commit, parent],
                'Le commit approuvé n’est pas le descendant direct de la base vérifiée.')
    changed = _up_changed(checkout, parent, commit)
    _up_require(changed and changed == set(commit_record['changed_paths']) and all(
                p == 'kristals/index.json' or any(p.startswith('kristals/' + s + '/') for s in slugs)
                for p in changed), 'Le commit contient des changements hors sélection.')
    receipt = _up_read_receipt(checkout, commit_record['receipt'], slugs, parent, commit_record['plan_token'])
    _up_validate_tree(fed, checkout, commit, parent, slugs, receipt)
    remote = fed._private_remote(repo)
    if isinstance(remote, dict) and isinstance(remote.get('permissions'), dict):
        _up_require(remote['permissions'].get('push') is True, 'GitHub ne confirme pas la permission de pousser.')
    _up_require(fed._remote_head(repo) == parent, 'La branche distante a avancé. Aucun push; examiner la divergence.')
    _up_require(fed._checkout(fed._safe(clones), repo)[1] == commit and not _up_status(checkout),
                'HEAD ou copie de travail modifié pendant les précontrôles de publication.')
    policy = verify_request(fed, clones, commit_record, registry, owner_confirmation=owner_confirmation, protected_roots=protected_roots)
    _up_require(policy['request_digest']==expected_request_digest, 'Demande de publication modifiée après validation.')
    if log:
        log('Publication privée approuvée par le propriétaire : ' + repo + ' @ ' + commit + ' ; aucune qualification indépendante établie.')
    # Non forcé, pas de tags automatiques ni de sous-modules, pas de branche
    # symbolique mouvante. Le hook pre-push éventuel et les politiques serveur
    # restent actifs. Toute incertitude bloque le lot; la reprise est manuelle.
    before_push()  # journaliser l'incertitude au point de franchissement réseau
    _up_git(checkout, 'push', '--porcelain', '--no-follow-tags', '--recurse-submodules=no',
            'origin', commit + ':refs/heads/main', timeout=240)
    fed._private_remote(repo)
    _up_require(fed._remote_head(repo) == commit, 'Push non confirmé par le SHA distant. Ne pas réessayer automatiquement.')
    _up_require(fed._checkout(fed._safe(clones), repo)[1] == commit and not _up_status(checkout),
                'SHA distant confirmé, mais clone local modifié pendant le push. Examiner avant de poursuivre.')
    if log:
        log('Publication GitHub privée confirmée : ' + repo + ' @ ' + commit)
    return {**commit_record, 'status': 'PUSH_CONFIRMED', 'push_performed': True,
            'remote_sha': commit, 'private_policy_verification': policy,
            'qualification_evidence_verified_by_manager': False,
            'url': 'https://github.com/' + fed.OWNER + '/' + repo + '/tree/' + commit + '/kristals'}

# --- Activité, journal des commandes et consoles Windows invisibles ---
import contextlib
import ntpath
import time
import copy

def _redact(value):
    """Masquer les formes courantes de secrets; ne jamais tracer les environnements."""
    v=str(value)
    v=re.sub(r'(?i)(https?://)[^/@\s]+@',r'\1[identifiants masqués]@',v)
    v=re.sub(r'(?i)\b(?:gh[pousr]_[a-z0-9_]+|github_pat_[a-z0-9_]+)\b','[jeton masqué]',v)
    v=re.sub(r'(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s,;]+',r'\1[masqué]',v)
    v=re.sub(r'(?i)((?:github_token|gh_token|access_token|password|passwd|client_secret|api_key|token)\s*["\x27]?\s*[:=]\s*["\x27]?)\S+',r'\1[masqué]',v)
    return v

def _trace_description(argv):
    if not isinstance(argv,(list,tuple)) or not argv:
        return ('Commande externe', 'other', '')
    a=[os.fsdecode(os.fspath(x)) if isinstance(x,(str,bytes,os.PathLike)) else str(x) for x in argv]
    exe=ntpath.basename(a[0]).lower().removesuffix('.exe')
    if exe=='git':
        repo=''; i=1
        while i<len(a):
            if a[i] in ('-C','-c') and i+1<len(a):
                if a[i]=='-C':repo=ntpath.basename(a[i+1].rstrip('/\\'))
                i+=2
            elif a[i].startswith('-'):i+=1
            else:break
        operation=a[i] if i<len(a) and re.fullmatch(r'[\w-]+',a[i]) else 'commande'
        return ('git '+operation+(' • '+repo if repo else ''),'git',operation)
    if exe=='gh':
        op=a[1] if len(a)>1 and a[1] in ('api','auth','repo') else 'commande'
        return ('gh '+op,'gh',op)
    if exe.startswith('python') or exe in ('py','pyw'):
        script=next((ntpath.basename(x) for x in a[1:] if x.lower().endswith('.py')),None)
        kit_ops={'check','build-v9','build-discovery','read-surface','audit-discovery','inspect','check-v11','qualify-v11'}
        op=next((x for x in a[1:] if x in kit_ops),'')
        if script=='kristal.py' and op:
            idx=a.index(op);workspace=ntpath.basename(a[idx+1].rstrip('/\\')) if idx+1<len(a) else ''
            return ('Authoring Kit '+op+(' • '+workspace if workspace else ''),'kit',op)
        return ('Python'+(' • '+script if script else ' / KristalDiag'),'python',script or '')
    return ('Exécutable '+exe,'other','')

def _trace_safe(s):
    # Les séquences CSI et les NUL ne sont pas imprimables dans le journal Tk.
    s=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',str(s)).replace('\0','␀')
    return _redact(s)

def _trace_stream(value,kind,operation,label):
    if value is None:return []
    if isinstance(value,bytes):
        size=len(value);s=value.decode('utf-8','replace')
    else:
        s=str(value);size=len(s.encode('utf-8','replace'))
    if not s:return []
    # Éviter les réponses API, les blobs Git et le canon complet.
    readable=(label=='stderr' and kind!='gh') or (kind=='git' and operation in ('commit','push','add','status')) or kind=='kit'
    if not readable:return [f'    {label} : {size:,} octets capturés (contenu non affiché)']
    if kind=='kit' and label=='stdout' and s.lstrip().startswith(('{','[')):
        try:
            d=json.loads(s)
            if isinstance(d,dict):
                fields={k:d[k] for k in ('status','format','ready','verdict','slug','file_count','total_bytes','record_count','artifact_count','error_count','warning_count') if k in d and isinstance(d[k],(str,int,bool))}
                for k in ('errors','warnings','issues'):
                    if isinstance(d.get(k),list):fields[k+'_count']=len(d[k])
                return ['    stdout JSON : '+_trace_safe(json.dumps(fields,ensure_ascii=False))+f' ({size:,} octets)']
            return [f'    stdout JSON : {size:,} octets (contenu non affiché)']
        except (ValueError,TypeError):pass
    cleaned=_trace_safe(s)
    lines=cleaned.splitlines()
    # Limite à l'affichage, sans toucher aux sorties retournées par subprocess.
    excerpt='\n'.join(lines[-25:])[-2400:]
    result=[f'    {label} : {size:,} octets'+(' (extrait final)' if len(excerpt)<len(cleaned.strip()) else '')]
    result.extend('      '+line for line in excerpt.splitlines() if line.strip())
    return result

def _quiet_windows_parameters(kwargs,sp=subprocess):
    """Console invisible au démarrage, héritée par les outils enfants ordinaires."""
    kw=dict(kwargs)
    old=kw.get('startupinfo')
    info=old.copy() if old is not None and hasattr(old,'copy') else copy.copy(old) if old is not None else sp.STARTUPINFO()
    info.dwFlags|=sp.STARTF_USESHOWWINDOW
    info.wShowWindow=sp.SW_HIDE
    kw['startupinfo']=info
    flags=int(kw.get('creationflags',0))
    # CREATE_NO_WINDOW ne fournit aucune console à hériter aux petits-enfants.
    # Créer une console cachée d'emblée évite aussi leurs nouvelles fenêtres.
    flags&=~(getattr(sp,'CREATE_NO_WINDOW',0)|getattr(sp,'DETACHED_PROCESS',0))
    kw['creationflags']=flags|sp.CREATE_NEW_CONSOLE
    return kw

def _console_python(argv):
    if not isinstance(argv,(tuple,list)) or not argv:return argv
    try:
        first=Path(os.fsdecode(os.fspath(argv[0])))
        if first.name.casefold()=='pythonw.exe':
            matching=first.with_name('python.exe')
            if matching.is_file():return [str(matching),*argv[1:]]
    except (TypeError,OSError):pass
    return argv

@contextlib.contextmanager
def monitored_processes(trace,activity):
    """Portée limitée au worker. Streams, timeout, check et résultats préservés."""
    original_run=subprocess.run
    original_popen=subprocess.Popen
    if os.name=='nt':
        class HiddenPopen(original_popen):
            def __init__(self,args,*rest,**kw):
                super().__init__(_console_python(args),*rest,**_quiet_windows_parameters(kw))
        subprocess.Popen=HiddenPopen
    def run(*args,**kwargs):
        argv=args[0] if args else kwargs.get('args')
        desc,kind,op=_trace_description(argv)
        started=time.monotonic()
        activity('start',desc)
        trace('▶ '+desc)
        try:
            result=original_run(*args,**kwargs)
            trace(f'{"✓" if result.returncode==0 else "!"} {desc} | code {result.returncode} | {time.monotonic()-started:.2f} s')
            for label,value in (('stdout',result.stdout),('stderr',result.stderr)):
                for line in _trace_stream(value,kind,op,label):trace(line)
                stream=kwargs.get(label)
                if value is None and hasattr(stream,'name') and isinstance(stream.name,(str,os.PathLike)):
                    try:
                        path=Path(stream.name)
                        trace(f'    {label} → {path.name} ({path.stat().st_size:,} octets; rapport de diagnostic)')
                    except OSError:pass
            return result
        except subprocess.CalledProcessError as exc:
            trace(f'! {desc} | code {exc.returncode} | {time.monotonic()-started:.2f} s')
            for label,value in (('stdout',exc.stdout),('stderr',exc.stderr)):
                for line in _trace_stream(value,kind,op,label):trace(line)
            raise
        except subprocess.TimeoutExpired:
            trace(f'! {desc} | délai dépassé | {time.monotonic()-started:.2f} s')
            raise
        except Exception as exc:
            trace('! '+desc+' | '+type(exc).__name__+' | '+f'{time.monotonic()-started:.2f} s')
            raise
        finally:
            activity('end',desc)
    subprocess.run=run
    try:
        yield
    finally:
        subprocess.run=original_run
        subprocess.Popen=original_popen

# --- Découverte locale des sessions de reprise (aucune écriture ni réseau) ---
import json as _ps_json
import os as _ps_os
import re as _ps_re
import subprocess as _ps_subprocess
from pathlib import Path as _PSPath, PurePosixPath as _PSPurePath

_PS_OID = _ps_re.compile(r'^[a-f0-9]{40}$')
_PS_NAME = _ps_re.compile(r'^[a-z0-9][a-z0-9-]*$')


def _ps_need(value, message):
    if not value:
        raise ValueError(message)


def _ps_git(checkout, *args, allow_missing=False):
    """Git local seulement : pas de hooks fsmonitor, verrou optionnel ou lazy fetch."""
    env = dict(_ps_os.environ, GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1',
               GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_PROTOCOL_FROM_USER='0',
               GIT_ALLOW_PROTOCOL='')
    for key in tuple(env):
        if key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                   'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
                   'GIT_CONFIG_COUNT', 'GIT_CONFIG_PARAMETERS', 'GIT_NAMESPACE',
                   'GIT_REPLACE_REF_BASE') or key.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_')):
            env.pop(key, None)
    opts = ['git', '--no-pager', '--no-optional-locks', '--no-replace-objects',
            '-c', 'protocol.allow=never', '-c', 'core.fsmonitor=false',
            '-c', 'core.untrackedCache=false', '-C', str(checkout)]
    try:
        result = _ps_subprocess.run(opts + list(args), capture_output=True, check=False,
            env=env, timeout=30, creationflags=getattr(_ps_subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, _ps_subprocess.TimeoutExpired) as exc:
        raise ValueError('Lecture Git locale indisponible.') from exc
    if allow_missing and result.returncode == 1:
        return None
    _ps_need(result.returncode == 0, 'Lecture Git locale refusée (' + args[0] + ').')
    return result.stdout


def _ps_text(checkout, *args, **kwargs):
    result = _ps_git(checkout, *args, **kwargs)
    return result.decode('utf-8', 'strict').strip() if result is not None else None


def _ps_checkout(clones, repo, fed):
    checkout = _source_safe_path(clones / repo)
    _ps_need(checkout.is_dir(), 'Clone local absent : ' + repo)
    _ps_need(checkout.parent == clones, 'Racine du clone incompatible.')
    values = _ps_text(checkout, 'rev-parse', '--is-bare-repository', '--show-toplevel', 'HEAD').splitlines()
    _ps_need(len(values) == 3 and values[0] == 'false' and
             _source_safe_path(values[1]) == checkout and _PS_OID.fullmatch(values[2]),
             'Racine Git ou HEAD invalide.')
    _ps_need(_ps_text(checkout, 'symbolic-ref', '--quiet', 'HEAD') == 'refs/heads/main',
             'Branche locale main requise.')
    for args in (('remote', 'get-url', 'origin'), ('remote', 'get-url', '--push', 'origin')):
        match = fed.GITHUB.fullmatch(_ps_text(checkout, *args))
        _ps_need(match and match.group(1).casefold() == (fed.OWNER + '/' + repo).casefold(),
                 'Origin local incompatible.')
    return checkout, values[2]


def _ps_routes(cfg, fed, entries=None):
    # Le registre local validé fait autorité; la présentation n'est pas une autorisation.
    registry = fed.load_registry(_PSPath(cfg['registry']))
    return {repo: set(row['members']) for repo, row in registry['repositories'].items()}


def _ps_roots(cfg, work, clones):
    work, clones = _source_safe_path(work), _source_safe_path(clones)
    _ps_need(work == _source_safe_path(cfg['work']) and clones == _source_safe_path(cfg['clones']),
             'Racines différentes des réglages.')
    _ps_need(not work.is_relative_to(clones) and not clones.is_relative_to(work),
             'Sessions et clones doivent être séparés.')
    _source_no_git(work)
    return work, clones


def _ps_session_file(path, work):
    path = _source_safe_path(path)
    _ps_need(path.name == 'session.json' and path.parent.parent == work and path.is_file(),
             'Choisir le journal session.json d’un dossier de session sous la racine privée.')
    return path


def _ps_potential(data, routes):
    """Identification prudente même si le reste du journal est invalide."""
    records = data.get('records', [])
    if not isinstance(records, list):
        return []
    return [(r['repo'], r['commit']) for r in records if isinstance(r, dict)
            and isinstance(r.get('repo'), str) and r['repo'] in routes
            and isinstance(r.get('commit'), str) and _PS_OID.fullmatch(r['commit'])]


def _ps_shape(path, data, routes):
    _ps_need(data.get('format') == 'kristal-updater-session/1', 'Format de session non reconnu.')
    records, published = data.get('records'), data.get('published')
    _ps_need(isinstance(records, list) and isinstance(published, list) and
             all(isinstance(r, dict) and isinstance(r.get('repo'), str) and r['repo'] in routes for r in records)
             and all(isinstance(r, str) and r in routes for r in published), 'Journal de session invalide.')
    names = [r['repo'] for r in records]
    _ps_need(len(names) == len(set(names)) and len(published) == len(set(published)) and
             set(published) <= set(names), 'Dépôts dupliqués ou publication sans enregistrement.')
    _ps_need(all(isinstance(r.get('commit'), str) and _PS_OID.fullmatch(r['commit'])
                 for r in records if r['repo'] in published), 'Publication enregistrée sans SHA valide.')
    for rec in records:
        if rec.get('commit') is None:
            _ps_need(rec['repo'] not in published and rec.get('status') == 'NO_CHANGES'
                     and rec.get('no_changes') is True, 'Enregistrement sans commit incohérent.')
        else:
            _ps_need(isinstance(rec['commit'], str) and _PS_OID.fullmatch(rec['commit']) and
                     rec.get('status') == 'LOCAL_COMMIT_PREPARED' and rec.get('no_changes') is False,
                     'Commit préparé ou état du journal invalide.')
    return [r for r in records if r.get('commit') and r['repo'] not in published]


def _ps_record(rec, checkout, clones, head, routes):
    repo, commit, parent, slugs = rec['repo'], rec['commit'], rec.get('parent'), rec.get('slugs')
    _ps_need(commit == head, 'Le SHA préparé ne correspond plus au HEAD local de ' + repo + '.')
    _ps_need(isinstance(parent, str) and _PS_OID.fullmatch(parent) and parent != commit,
             'Parent absent ou invalide.')
    _ps_need(isinstance(slugs, list) and slugs and all(isinstance(s,str) and _PS_NAME.fullmatch(s) and
             s in routes[repo] for s in slugs) and len(set(slugs)) == len(slugs), 'Routage des Kristals invalide.')
    for key in ('path', 'checkout'):
        _ps_need(isinstance(rec.get(key), str) and _source_safe_path(rec[key]) == checkout,
                 'Chemin du clone différent de celui de la session.')
    _ps_need(isinstance(rec.get('plan_token'), str) and bool(rec['plan_token']), 'Jeton de copie absent.')
    _ps_need(isinstance(rec.get('receipt'), str) and isinstance(rec.get('backup_receipt'), str),
             'Reçu de copie absent du journal.')
    receipt = _source_safe_path(rec['receipt'])
    expected_root = _source_safe_path(clones / 'KRISTAL-PRIVATE-SYNC-BACKUPS')
    _ps_need(receipt == _source_safe_path(rec['backup_receipt']) and receipt.name == 'receipt.json'
             and receipt.parent.parent == expected_root and receipt.is_file() and
             not (receipt.parent / 'RESTORED').exists(), 'Reçu de copie absent, déplacé ou restauré.')
    changed = rec.get('changed_paths')
    _ps_need(isinstance(changed, list) and changed and all(isinstance(p, str) and p and
             '\\' not in p and not _PSPurePath(p).is_absolute() and
             all(part not in ('', '.', '..') for part in p.split('/')) and
             (p == 'kristals/index.json' or any(p.startswith('kristals/' + s + '/') for s in slugs))
             for p in changed) and len(changed) == len(set(changed)) and rec.get('paths') == changed,
             'Chemins modifiés hors sélection ou incohérents.')
    _ps_need(_ps_text(checkout, 'rev-list', '--parents', '-n', '1', commit).split() == [commit,parent],
             'Le commit ne descend pas directement de son parent enregistré.')
    raw = _ps_git(checkout, 'diff', '--no-ext-diff', '--no-textconv', '--name-only', '-z',
                  '--no-renames', parent, commit, '--')
    _ps_need(raw.endswith(b'\0') and set(raw[:-1].decode('utf-8','strict').split('\0')) == set(changed),
             'Liste des modifications différente du commit enregistré.')
    _ps_need(not _ps_git(checkout,'status','--porcelain=v1','-z','--untracked-files=all','--no-renames'),
             'Clone local modifié depuis le commit ; publication bloquée.')
    _ps_need(_ps_text(checkout,'rev-parse','HEAD') == head, 'Le HEAD local a changé pendant la lecture.')


def _ps_compatible_settings(old, cfg, pending, fed):
    if old == cfg:
        data=fed.load_registry(_PSPath(cfg['registry']))
        return all(fed.registry_visibility(data,r['repo'])=='private' for r in pending)
    if not isinstance(old,dict) or set(old)!=set(cfg):
        return False
    if any(old[k]!=cfg[k] for k in cfg if k not in ('registry','r9')):
        return False
    if old.get('r9')!=cfg.get('r9') and cfg.get('r9')!='':
        return False
    try:
        a=fed.load_registry(_PSPath(old['registry']));b=fed.load_registry(_PSPath(cfg['registry']))
        if a.get('format')!='koa.manager.github-federation-registry/1.0' or b.get('format')!='koa.manager.github-federation-registry/2.0' or b.get('parent_registry_digest')!=a.get('registry_digest'):
            return False
        for rec in pending:
            repo=rec['repo'];slugs=set(rec['slugs'])
            if not repo.startswith('kristal-') or len(slugs)!=1 or repo not in a['repositories'] or repo not in b['repositories']:
                return False
            old_members=a['repositories'][repo]['members'];new_members=b['repositories'][repo]['members']
            if set(old_members)!=slugs or set(new_members)!=slugs or fed.registry_visibility(b,repo)!='private':
                return False
            if any(old_members[x]['state_ref']!=new_members[x]['state_ref'] for x in slugs):
                return False
        return True
    except (ValueError,OSError,TypeError,KeyError,AttributeError,RuntimeError):
        return False

def _ps_load_choice(path, data, cfg, routes, clones, checkout_for, fed):
    pending = _ps_shape(path, data, routes)
    _ps_need(data.get('publication_uncertain') is False,
             'Publication incertaine : vérifier GitHub manuellement ; aucune reprise proposée.')
    _ps_need(_ps_compatible_settings(data.get('settings'),cfg,pending,fed), 'Emplacements ou routage de la session incompatibles avec le registre actif.')
    _ps_need(data.get('qualification') == 'NOT_EVALUATED_BY_UPDATER', 'État de qualification du journal invalide.')
    _ps_need(bool(pending), 'Aucun commit en attente dans ce journal.')
    for rec in pending:
        checkout, head = checkout_for(rec['repo'])
        _ps_record(rec, checkout, clones, head, routes)
    return {'path': path, 'records': data['records'], 'published': data['published'], 'pending': pending, 'settings': data['settings']}


def scan_pending_sessions(cfg, work, clones, fed, entries=None, log=None):
    """Inventaire local. Un candidat n'est ni une qualification ni une preuve distante.

    Les SHA courants appartiennent au clone local, pas à GitHub. Les ambiguïtés
    ne sont résolues ni par le nom du dossier ni par sa date. Une reprise valide
    doit couvrir tous les commits non marqués publiés dans le même journal.
    """
    work, clones = _ps_roots(cfg, work, clones)
    routes = _ps_routes(cfg, fed, entries)
    choices, warnings, blocked, checkout_cache = [], [], set(), {}
    def warn(message):
        warnings.append(message)
        if log:
            log('! ' + message)
    def checkout_for(repo):
        if repo not in checkout_cache:
            try:
                checkout_cache[repo] = _ps_checkout(clones, repo, fed)
            except (ValueError, OSError, UnicodeError) as exc:
                checkout_cache[repo] = exc
        result = checkout_cache[repo]
        if isinstance(result, Exception):
            raise ValueError(str(result))
        return result
    def matched(potential):
        matched_repos = set()
        for repo, sha in potential:
            try:
                if checkout_for(repo)[1] == sha:
                    matched_repos.add(repo)
            except (OSError, ValueError, UnicodeError):
                pass
        return matched_repos
    if log:
        log('Recherche locale des sessions à reprendre (aucune lecture GitHub).')
    _ps_need(not work.exists() or work.is_dir(), 'Dossier privé des sessions invalide.')
    for folder in sorted(work.iterdir() if work.is_dir() else (), key=lambda p:p.name.casefold(), reverse=True):
        if not folder.is_dir() or not (folder / 'session.json').exists():
            continue
        try:
            path = _ps_session_file(folder / 'session.json', work)
            data = _source_json(path)
        except (OSError, ValueError, UnicodeError):
            warn(folder.name + ' : journal de session illisible ou chemin interdit.')
            continue
        potential = _ps_potential(data, routes)
        try:
            pending = _ps_shape(path, data, routes)
        except (ValueError, TypeError) as exc:
            blocked.update(matched(potential))
            warn(folder.name + ' : ' + str(exc))
            continue
        if not pending and data.get('publication_uncertain') is False:
            continue
        try:
            choice = _ps_load_choice(path, data, cfg, routes, clones, checkout_for, fed)
            choices.append(choice)
        except (ValueError, OSError, TypeError, UnicodeError) as exc:
            # Ignore les membres déjà publiés si la session est normalement close
            # pour ces membres. Une incertitude de push interdit toute déduction.
            if data.get('publication_uncertain') is False:
                potential = [(r['repo'], r['commit']) for r in pending]
            blocked.update(matched(potential))
            warn(folder.name + ' : ' + str(exc))
    # Plusieurs journaux revendiquent le même HEAD : ne jamais décider au hasard.
    counts = {}
    for choice in choices:
        for rec in choice['pending']:
            counts[rec['repo']] = counts.get(rec['repo'], 0) + 1
    for repo, count in counts.items():
        if count > 1:
            blocked.add(repo)
            warn(repo + ' : plusieurs journaux correspondent au même commit local. Revue manuelle nécessaire.')
    # Un journal de lot n'est pas scindé automatiquement; propager les blocages.
    while True:
        added = {r['repo'] for choice in choices if any(r['repo'] in blocked for r in choice['pending'])
                 for r in choice['pending']} - blocked
        if not added:
            break
        blocked.update(added)
    choices = [choice for choice in choices if not any(r['repo'] in blocked for r in choice['pending'])]
    by_repo = {rec['repo']: [choice] for choice in choices for rec in choice['pending']}
    # Déceler aussi un commit possiblement créé avant l'enregistrement du journal.
    # origin/main est uniquement une référence EN CACHE. Une divergence de ce
    # cache n'est pas une preuve que le commit est absent de GitHub.
    unmatched = set()
    for repo in sorted(set(routes) - set(by_repo) - blocked):
        try:
            checkout = _source_safe_path(clones / repo)
            if not checkout.is_dir() or not (checkout / '.git').exists():
                continue
            raw = _ps_text(checkout, 'for-each-ref', '--format=%(refname) %(objectname)',
                           'refs/heads/main', 'refs/remotes/origin/main')
            refs = dict(line.split(' ', 1) for line in raw.splitlines())
            local, tracking = refs.get('refs/heads/main'), refs.get('refs/remotes/origin/main')
            if local and tracking and _PS_OID.fullmatch(local) and _PS_OID.fullmatch(tracking) and local != tracking:
                unmatched.add(repo)
                warn(repo + ' : main local différent du cache origin/main, sans session exacte reprenable. '
                     + 'Cette référence locale peut être périmée ; comparer GitHub avant de conclure.')
        except (ValueError, OSError, UnicodeError):
            warn(repo + ' : état des références Git locales non lisible.')
    if log:
        log(f'{len(choices)} session(s) locale(s) reprenable(s) ; {len(blocked)} dépôt(s) à examiner. GitHub non vérifié.')
    return {'choices': choices, 'by_repo': by_repo, 'warnings': warnings, 'blocked_repos': blocked,
            'unmatched_repos': unmatched}


def validate_pending_session(path, cfg, work, clones, fed, entries=None):
    """Revalider la session sélectionnée et les conflits actuels avant son chargement."""
    work, clones = _ps_roots(cfg, work, clones)
    path = _ps_session_file(path, work)
    result = scan_pending_sessions(cfg, work, clones, fed, entries=entries)
    for choice in result['choices']:
        if choice['path'] == path:
            return choice
    relevant = [message for message in result['warnings'] if path.parent.name in message]
    raise ValueError('Session non reprenable en lecture locale. ' + (' '.join(relevant) if relevant else
                    'Aucun SHA exact disponible ou conflit avec un autre journal. Vérifier les sessions et GitHub.'))


# --- Application Windows (Tkinter) ---
import datetime as dt
import importlib
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# kOA UI Design Definition, Facet v0.8.0 — light operational profile.
UI_PALETTE = dict(canvas='#ECECEA',surface='#FAFAF8',raised='#E5E7E4',text='#212728',muted='#555F61',
    line='#D2D5D3',controlLine='#7B8584',selection='#E1ECE8',brand='#1E6864',onPrimary='#FFFFFF',
    warning='#855000',danger='#A02535',success='#236342',info='#245E87')
HOME=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Kristal'/'Updater'
SETTINGS=HOME/'settings.json'
ROOT=Path(r'C:\mycode\Kristal')
GROUPS_FR=dict(zip('formal-sciences physical-sciences space-sciences earth-sciences climate-water-risk life-sciences health-sciences agriculture-food engineering-systems industry-materials built-environment mobility-transport digital-technologies social-sciences-education economy-organizations law-governance public-powers philosophy-knowledge arts-culture-communication history religion-mythology games-sports koa Autonomes'.split(),['Sciences formelles','Sciences physiques','Sciences de l’espace','Sciences de la Terre','Climat, eau et risques','Sciences de la vie','Santé','Agriculture et alimentation','Ingénierie et systèmes','Industrie et matériaux','Environnement bâti','Mobilité et transport','Technologies numériques','Sciences sociales et éducation','Économie et organisations','Droit et gouvernance','Pouvoirs publics','Philosophie et connaissance','Arts, culture et communication','Histoire','Religion et mythologie','Jeux et sports','KoA','Dépôts autonomes']))

def save_json(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf8') as f:
            json.dump(obj,f,ensure_ascii=False,indent=2,default=str);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def load_settings():
    here=Path(__file__).resolve().parent
    manager=next((p for p in (here,here/'Kristal-Manager',ROOT/'Kristal-Manager') if (p/'kristal_manager/github_federation.py').is_file()),ROOT/'Kristal-Manager')
    root=manager.parent
    cfg=dict(manager=str(manager),locals=str(root/'locals'),clones=os.environ.get('KRISTAL_FEDERATION_CLONES',str(root/'Kristal-GitHub')),kit=str(root/'Kristal-Authoring-Kit/tools/kristal.py'),registry=str(Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Kristal/github-federation/registry.json'),r9='',work=str(HOME/'runs'))
    try:
        val=json.loads(SETTINGS.read_text(encoding='utf8'));cfg.update({k:v for k,v in val.items() if k in cfg and isinstance(v,str)})
    except (OSError,ValueError,AttributeError):pass
    return cfg

def manager_module(cfg):
    root=Path(cfg['manager']).expanduser().resolve(strict=True)
    if not (root/'kristal_manager/github_federation.py').is_file():raise RuntimeError('Choisir le dossier racine du Manager.')
    previous=sys.modules.get('kristal_manager.github_federation')
    if previous and Path(previous.__file__).resolve().parent.parent!=root:raise RuntimeError('Manager changé : redémarrer le lanceur.')
    if str(root) not in sys.path:sys.path.insert(0,str(root))
    fed=importlib.import_module('kristal_manager.github_federation')
    if Path(fed.__file__).resolve().parent.parent!=root:raise RuntimeError('Module Manager incompatible.')
    for module in ('kristal_manager.publication_continuity','kristal_manager.private_owner_gate'):
        checked=importlib.import_module(module)
        if not Path(checked.__file__).resolve().is_relative_to(root):raise RuntimeError('Module de continuité incompatible.')
    return fed

def checked_paths(cfg,fed):
    p={k:fed._safe(Path(v)) for k,v in cfg.items() if v}
    for k in ('manager','locals','clones'):
        if not p[k].is_dir():raise RuntimeError('Dossier absent : '+str(p[k]))
    for k in ('kit','registry','r9'):
        if k in p and not p[k].is_file():raise RuntimeError('Fichier absent : '+str(p[k]))
    for k in ('work','registry','r9'):
        if k not in p:continue
        fed._outside_git(p[k])
        for base in (p['locals'],p['clones']):
            if p[k].is_relative_to(base) or base.is_relative_to(p[k]):raise RuntimeError(k+' doit rester hors sources/clones.')
    for a,b in [('locals','clones'),('manager','locals'),('manager','clones')]:
        if p[a].is_relative_to(p[b]) or p[b].is_relative_to(p[a]):raise RuntimeError('Racines incompatibles : '+a+' / '+b)
    return p

def plan_text(plans):
    lines=[f"TOTAL : {sum(p['selected_count'] for p in plans.values())} Kristals sélectionnés | {sum(p['retire_count'] for p in plans.values())} retraits | {sum(len(q['copy_or_update']) for p in plans.values() for q in p['projects'])} copies/mises à jour",'']
    for repo,p in plans.items():
        lines.extend([repo,'  Jeton : '+p['plan_token'],f"  {p['selected_count']} sélectionnés · {p['preserved_count']} préservés · {p['retire_count']} retraits",'  kristals/index.json (index de collection)'])
        for q in p['projects']:
            lines.append('  '+q['slug']+' — '+q['mode']);lines.extend('    +/~ '+f for f in q['copy_or_update']);lines.extend('    − '+f for f in q['retire_selected_only'])
        lines.append('')
    return '\n'.join(lines)

def commit_text(records):
    lines=[]
    for r in records:
        lines.extend([r['repo'],'  SHA exact : '+r['commit'],'  Parent : '+r['parent'],'  Kristals : '+', '.join(r['slugs'])]);lines.extend('    '+p for p in r.get('changed_paths',[]));lines.append('')
    return '\n'.join(lines)

class App:
    def __init__(self,root):
        self.root=root;self.cfg=load_settings();self.entries={};self.checked=set();self.archives={};self.q=queue.Queue();self.busy=False;self.run_dir=None;self.records=[];self.published=set();self.uncertain=False;self.cfg_run=None
        self.started=None;self.proc_started=None;self.proc_name='';self.command_count=0;self.waiting_review=False;self.sync_status={}
        self.pending_scan={'choices':[],'by_repo':{},'warnings':[],'blocked_repos':set()}
        self.catalog_ready=False;self.logs_visible=True
        root.title('Kristal Updater — Fédération GitHub · privé / public')
        root.geometry(f'{min(1400,max(900,root.winfo_screenwidth()-100))}x{min(880,max(620,root.winfo_screenheight()-100))}');root.minsize(900,620)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.layout();root.after(100,self.poll);root.after(200,self.refresh);root.after(250,self.tick_activity)

    def setup_styles(self):
        p=UI_PALETTE;c=self.colors=dict(p,ink=p['text'],control=p['controlLine'],selected=p['selection'],primary=p['brand'],hover='#195B57',pressed='#144D49',log='#242B2E',logink='#F8FAF9',logmuted='#C2CBCC')
        self.root.configure(bg=c['canvas']);s=ttk.Style(self.root)
        if 'clam' in s.theme_names():s.theme_use('clam')
        s.configure('.',font=('Segoe UI',10),background=c['canvas'],foreground=c['ink'])
        for k in ('TFrame','TLabel','TRadiobutton','TCheckbutton'):s.configure(k,background=c['canvas'],foreground=c['ink'])
        s.configure('Title.TLabel',font=('Segoe UI',21,'bold'),foreground=c['ink'])
        s.configure('Section.TLabel',font=('Segoe UI',12,'bold'),foreground=c['ink'])
        s.configure('Muted.TLabel',foreground=c['muted'])
        s.configure('Card.TFrame',background=c['surface'])
        for k,fg,ft in [('Card.TLabel',c['ink'],('Segoe UI',10)),('CardMuted.TLabel',c['muted'],('Segoe UI',10)),('CardTitle.TLabel',c['ink'],('Segoe UI',12,'bold')),('CardWarning.TLabel',c['warning'],('Segoe UI',10,'bold')),('CardDanger.TLabel',c['danger'],('Segoe UI',10,'bold')),('CardSuccess.TLabel',c['success'],('Segoe UI',10,'bold'))]:
            s.configure(k,background=c['surface'],foreground=fg,font=ft)
        s.configure('TButton',padding=(10,6),background=c['surface'],foreground=c['ink'],bordercolor=c['control'],lightcolor=c['surface'],darkcolor=c['surface'],focuscolor=c['primary'])
        s.map('TButton',background=[('disabled',c['raised']),('pressed',c['selected']),('active',c['raised'])],foreground=[('disabled',c['muted'])],bordercolor=[('focus',c['primary'])])
        s.configure('Accent.TButton',background=c['primary'],foreground='white',font=('Segoe UI',10,'bold'),padding=(16,8),bordercolor=c['primary'],lightcolor=c['primary'],darkcolor=c['primary'],focuscolor='white')
        s.map('Accent.TButton',background=[('disabled',c['raised']),('pressed',c['pressed']),('active',c['hover'])],foreground=[('disabled',c['muted'])],bordercolor=[('disabled',c['line']),('focus',c['ink'])],lightcolor=[('disabled',c['raised'])],darkcolor=[('disabled',c['raised'])])
        s.configure('TEntry',fieldbackground=c['surface'],bordercolor=c['control'],padding=(6,4),foreground=c['ink'])
        s.configure('TCombobox',fieldbackground=c['surface'],background=c['surface'],bordercolor=c['control'],padding=(5,4),foreground=c['ink'])
        s.map('TCombobox',fieldbackground=[('readonly',c['surface'])],selectbackground=[('readonly',c['surface'])],selectforeground=[('readonly',c['ink'])])
        s.configure('Treeview',rowheight=30,font=('Segoe UI',10),fieldbackground=c['surface'],background=c['surface'],foreground=c['ink'],bordercolor=c['line'],relief='flat')
        s.map('Treeview',background=[('selected',c['selected'])],foreground=[('selected',c['ink'])])
        s.configure('Treeview.Heading',font=('Segoe UI',10,'bold'),padding=(8,7),background=c['raised'],foreground=c['ink'],relief='flat')
        s.map('Treeview.Heading',background=[('active',c['selected'])])
        s.configure('TProgressbar',background=c['primary'],troughcolor=c['raised'],bordercolor=c['line'],lightcolor=c['primary'],darkcolor=c['primary'])
        s.configure('TSeparator',background=c['line']);s.configure('TPanedwindow',background=c['canvas'])

    def layout(self):
        self.setup_styles();c=self.colors
        page=ttk.Frame(self.root,padding=(18,14));page.pack(fill='both',expand=True)
        top=ttk.Frame(page);top.pack(fill='x')
        headline=ttk.Frame(top);headline.pack(side='left')
        ttk.Label(headline,text='Kristal Updater',style='Title.TLabel').pack(anchor='w')
        ttk.Label(headline,text='Fédération GitHub · privé / public',style='Muted.TLabel').pack(anchor='w',pady=(1,0))
        self.config_btn=ttk.Button(top,text='Emplacements…',command=self.configure);self.config_btn.pack(side='right',anchor='n',padx=(8,0))
        self.resume_btn=ttk.Button(top,text='Ouvrir une session…',command=self.resume);self.resume_btn.pack(side='right',anchor='n')
        ttk.Separator(page).pack(fill='x',pady=(10,10))
        self.pending_banner=tk.Frame(page,bg=c['surface'],highlightthickness=1,highlightbackground=c['line'])
        self.banner_mark=tk.Frame(self.pending_banner,bg=c['warning'],width=4);self.banner_mark.pack(side='left',fill='y')
        body=ttk.Frame(self.pending_banner,style='Card.TFrame',padding=(12,8));body.pack(side='left',fill='both',expand=True)
        self.banner_title=tk.StringVar();self.banner_message=tk.StringVar()
        self.banner_label=ttk.Label(body,textvariable=self.banner_title,style='CardTitle.TLabel');self.banner_label.pack(anchor='w')
        self.banner_desc=ttk.Label(body,textvariable=self.banner_message,style='CardMuted.TLabel',wraplength=800,justify='left');self.banner_desc.pack(fill='x',anchor='w',pady=(2,0))
        self.banner_btn=ttk.Button(self.pending_banner,text='Reprendre…',command=self.resume_discovered);self.banner_btn.pack(side='right',padx=12,pady=8)
        self.pending_banner.bind('<Configure>',lambda e:self.banner_desc.configure(wraplength=max(240,e.width-235)))
        self.vertical=ttk.Panedwindow(page,orient='vertical');self.vertical.pack(fill='both',expand=True)
        workspace=ttk.Frame(self.vertical);self.vertical.add(workspace,weight=5)
        header=ttk.Frame(workspace);header.pack(fill='x',pady=(0,7))
        ttk.Label(header,text='Kristals',style='Section.TLabel').pack(side='left')
        self.count=tk.StringVar(value='Chargement…');ttk.Label(header,textvariable=self.count,style='Muted.TLabel').pack(side='left',padx=(10,0))
        self.reload_btn=ttk.Button(header,text='Actualiser',command=self.refresh);self.reload_btn.pack(side='right')
        self.compare_btn=ttk.Button(header,text='Comparer à GitHub',command=self.compare_remote);self.compare_btn.pack(side='right',padx=(0,7))
        filters=ttk.Frame(workspace);filters.pack(fill='x',pady=(0,7))
        self.search=tk.StringVar();ttk.Label(filters,text='Rechercher').pack(side='left',padx=(0,6))
        self.search_box=ttk.Entry(filters,textvariable=self.search,width=23);self.search_box.pack(side='left',fill='x',expand=True)
        ttk.Button(filters,text='Effacer',command=lambda:self.search.set('')).pack(side='left',padx=(4,10))
        self.sort=tk.StringVar(value='Alphabétique');ttk.Label(filters,text='Tri').pack(side='left',padx=(0,5))
        self.sort_box=ttk.Combobox(filters,textvariable=self.sort,values=('Alphabétique','Par groupe GitHub'),state='readonly',width=19);self.sort_box.pack(side='left')
        self.state_filter=tk.StringVar(value='Tous les états');self.state_box=ttk.Combobox(filters,textvariable=self.state_filter,values=('Tous les états','Surfaces modifiées','Commits en attente','À examiner','Cochés','Dépôts privés','Dépôts publics'),state='readonly',width=18);self.state_box.pack(side='left',padx=(8,0))
        work=ttk.Panedwindow(workspace,orient='horizontal');work.pack(fill='both',expand=True)
        table=ttk.Frame(work,style='Card.TFrame');work.add(table,weight=5)
        cols=('check','title','visibility','sync','source','group','repo','archive')
        self.tree=ttk.Treeview(table,columns=cols,show='headings',selectmode='extended')
        for col,label,w,minw,stretch in [('check','✓',40,40,False),('title','Kristal',220,145,True),('visibility','Visibilité prévue',122,110,False),('sync','État',205,175,True),('source','Source',92,85,False),('group','Groupe',170,120,True),('repo','Dépôt GitHub',200,135,True),('archive','ZIP associé',150,95,True)]:
            self.tree.heading(col,text=label);self.tree.column(col,width=w,minwidth=minw,stretch=stretch,anchor='center' if col in ('check','source') else 'w')
        self.tree.tag_configure('checked',background=c['selected']);self.tree.tag_configure('blocked',foreground=c['danger']);self.tree.tag_configure('pending',foreground=c['warning']);self.tree.tag_configure('modified',foreground=c['info'])
        y=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);x=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview);self.tree.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        self.tree.grid(row=0,column=0,sticky='nsew');y.grid(row=0,column=1,sticky='ns');x.grid(row=1,column=0,sticky='ew');table.rowconfigure(0,weight=1);table.columnconfigure(0,weight=1)
        self.tree.bind('<Button-1>',self.click);self.tree.bind('<space>',self.space);self.tree.bind('<<TreeviewSelect>>',lambda e:self.inspect_selection())
        self.search.trace_add('write',lambda *_:self.render());self.sort_box.bind('<<ComboboxSelected>>',lambda e:self.render());self.state_box.bind('<<ComboboxSelected>>',lambda e:self.render())
        inspector=ttk.Frame(work,style='Card.TFrame',padding=(12,10),width=235);work.add(inspector,weight=1)
        ttk.Label(inspector,text='Détails de la ligne',style='CardTitle.TLabel').pack(anchor='w')
        self.inspector_title=tk.StringVar(value='Aucun Kristal sélectionné')
        self.inspector_meta=tk.StringVar(value='Sélectionnez une ligne pour voir son dépôt et sa source.')
        self.inspector_state=tk.StringVar();self.inspector_archive=tk.StringVar()
        self.detach_btn=ttk.Button(inspector,text='Retirer le ZIP',command=self.detach);self.detach_btn.pack(side='bottom',fill='x')
        self.attach_btn=ttk.Button(inspector,text='Associer un ZIP…',command=self.attach);self.attach_btn.pack(side='bottom',fill='x',pady=(0,4))
        inspect_labels=[]
        for var,style,pad in [(self.inspector_title,'CardTitle.TLabel',(10,5)),(self.inspector_state,'Card.TLabel',(0,5))]:
            label=ttk.Label(inspector,textvariable=var,style=style,wraplength=220,justify='left');label.pack(fill='x',anchor='w',pady=pad);inspect_labels.append(label)
        inspector.bind('<Configure>',lambda e:[l.configure(wraplength=max(145,e.width-25)) for l in inspect_labels])
        ibody=ttk.Frame(inspector,style='Card.TFrame');ibody.pack(fill='both',expand=True,pady=(0,7))
        self.inspector_text=tk.Text(ibody,wrap='word',width=23,height=5,bg=c['surface'],fg=c['ink'],font=('Segoe UI',10),relief='flat',borderwidth=0,padx=0,pady=3,state='disabled')
        isc=ttk.Scrollbar(ibody,orient='vertical',command=self.inspector_text.yview);self.inspector_text.configure(yscrollcommand=isc.set);self.inspector_text.pack(side='left',fill='both',expand=True);isc.pack(side='right',fill='y')
        self.inspect_labels=inspect_labels
        selection=ttk.Frame(workspace);selection.pack(fill='x',pady=(8,0))
        self.all_btn=ttk.Button(selection,text='Cocher visibles',command=self.select_all);self.all_btn.pack(side='left')
        self.modified_btn=ttk.Button(selection,text='Cocher modifiés',command=self.select_modified);self.modified_btn.pack(side='left',padx=6)
        self.clear_btn=ttk.Button(selection,text='Tout décocher',command=self.clear);self.clear_btn.pack(side='left')
        self.buttons=[self.all_btn,self.modified_btn,self.clear_btn,self.attach_btn,self.detach_btn]
        self.logs_panel=ttk.Frame(self.vertical);self.vertical.add(self.logs_panel,weight=2)
        lhead=ttk.Frame(self.logs_panel);lhead.pack(fill='x',pady=(7,5))
        ttk.Label(lhead,text='Journal d’activité',style='Section.TLabel').pack(side='left')
        self.verbose=tk.BooleanVar(value=True);ttk.Checkbutton(lhead,text='Détaillé',variable=self.verbose).pack(side='left',padx=(10,0))
        ttk.Button(lhead,text='Copier',command=self.copy_log).pack(side='right')
        ttk.Button(lhead,text='Ouvrir les journaux',command=self.open_log).pack(side='right',padx=6)
        logs=ttk.Frame(self.logs_panel);logs.pack(fill='both',expand=True)
        self.logbox=tk.Text(logs,height=7,wrap='word',bg=c['log'],fg=c['logink'],insertbackground=c['logink'],selectbackground=c['primary'],font=('Consolas',10),padx=10,pady=8,state='disabled',relief='flat')
        sc=ttk.Scrollbar(logs,orient='vertical',command=self.logbox.yview);self.logbox.configure(yscrollcommand=sc.set);self.logbox.pack(side='left',fill='both',expand=True);sc.pack(side='right',fill='y')
        self.logbox.tag_configure('command',foreground='#A9D7F4');self.logbox.tag_configure('ok',foreground='#C5E4D2');self.logbox.tag_configure('error',foreground='#FFC0C6');self.logbox.tag_configure('detail',foreground=c['logmuted'])
        action=ttk.Frame(page);action.pack(fill='x',pady=(10,0))
        self.activity_text=tk.StringVar(value='Inactif')
        self.activity_label=ttk.Label(action,textvariable=self.activity_text,font=('Segoe UI',10,'bold'),foreground=c['primary']);self.activity_label.pack(anchor='w',fill='x')
        row=ttk.Frame(action);row.pack(fill='x',pady=(5,0))
        self.update_btn=ttk.Button(row,text='Préparer la mise à jour',style='Accent.TButton',command=self.update);self.update_btn.pack(side='right')
        self.logs_btn=ttk.Button(row,text='Masquer le journal',command=self.toggle_logs);self.logs_btn.pack(side='right',padx=8)
        self.status=tk.StringVar(value='Chargement du registre local…')
        self.status_label=ttk.Label(row,textvariable=self.status,wraplength=600,justify='left',style='Muted.TLabel');self.status_label.pack(side='left',fill='x',expand=True,padx=(0,8))
        row.bind('<Configure>',lambda e:self.status_label.configure(wraplength=max(200,e.width-480)))
        self.progress=ttk.Progressbar(action,mode='indeterminate',length=150);self.progress.pack(fill='x',pady=(5,0))
        self.root.bind('<Control-f>',lambda e:self.search_box.focus_set())
        self.root.after_idle(lambda:self._initial_sashes(work))
        self.controls()

    def _initial_sashes(self,work):
        try:
            work.sashpos(0,max(440,work.winfo_width()-245))
            self.vertical.sashpos(0,max(240,int(self.vertical.winfo_height()*.68)))
        except tk.TclError:pass

    def toggle_logs(self):
        if self.logs_visible:
            self.vertical.forget(self.logs_panel);self.logs_btn.configure(text='Afficher le journal')
        else:
            self.vertical.add(self.logs_panel,weight=2);self.logs_btn.configure(text='Masquer le journal')
            self.root.after_idle(lambda:self.vertical.sashpos(0,max(220,int(self.vertical.winfo_height()*.70))))
        self.logs_visible=not self.logs_visible
    def configure(self):
        if self.busy:return
        win=tk.Toplevel(self.root);win.title('Emplacements Kristal');win.geometry('960x430');win.minsize(730,425);win.transient(self.root);win.grab_set()
        box=ttk.Frame(win,padding=15);box.pack(fill='both',expand=True);vars={}
        fields=[('manager','Dossier Manager',False),('locals','Sources locales',False),('clones','Clones GitHub',False),('kit','Kit : tools/kristal.py',True),('registry','Registre fédéré v1 / v2',True),('r9','Registre R9 précédent (facultatif)',True),('work','Dossier privé des sessions',False)]
        for i,(k,label,isfile) in enumerate(fields):
            ttk.Label(box,text=label).grid(row=i,column=0,sticky='w',padx=(0,8),pady=3)
            v=tk.StringVar(value=self.cfg.get(k,''));vars[k]=v;ttk.Entry(box,textvariable=v).grid(row=i,column=1,sticky='ew')
            def browse(v=v,f=isfile):
                p=filedialog.askopenfilename(parent=win) if f else filedialog.askdirectory(parent=win)
                if p:v.set(p)
            ttk.Button(box,text='Parcourir…',command=browse).grid(row=i,column=2,padx=6)
        box.columnconfigure(1,weight=1)
        ttk.Label(box,text='Registre v1 ou v2. R9 désigne uniquement la fédération historique à 45 hôtes ; laisser vide en v2.',wraplength=860).grid(row=7,column=0,columnspan=3,sticky='w',pady=8)
        def save():
            cfg={k:v.get().strip() for k,v in vars.items()}
            if any(not v for k,v in cfg.items() if k!='r9'):messagebox.showerror('Emplacements','Seul R9 est facultatif.',parent=win);return
            try:save_json(SETTINGS,cfg)
            except OSError as e:messagebox.showerror('Sauvegarde',str(e),parent=win);return
            self.cfg=cfg;self.catalog_ready=False;self.pending_scan={'choices':[],'by_repo':{},'warnings':[],'blocked_repos':set()};self.entries={};self.checked.clear();self.archives.clear();self.sync_status={};self.render();win.destroy();self.refresh()
        ttk.Button(box,text='Enregistrer',style='Accent.TButton',command=save).grid(row=8,column=1,sticky='e')
        ttk.Button(box,text='Annuler',command=win.destroy).grid(row=8,column=2)

    def active_pending(self):
        return [r for r in self.records if r.get('commit') and r['repo'] not in self.published]

    def relevant_choices(self):
        scan=self.pending_scan;repos={self.entries[s]['repo'] for s in self.checked if s in self.entries}
        related=[c for c in scan['choices'] if any(r['repo'] in repos for r in c['pending'])]
        return related or (scan['choices'] if not repos else [])

    def update_banner(self):
        active=self.active_pending();scan=self.pending_scan;choices=scan['choices'];blocked=scan['blocked_repos'];unmatched=scan.get('unmatched_repos',set())
        if not (active or choices or blocked or unmatched or scan.get('warnings') or scan.get('scan_error')):
            self.pending_banner.pack_forget();return
        if not self.pending_banner.winfo_manager():self.pending_banner.pack(fill='x',pady=(0,10),before=self.vertical)
        self.banner_mark.configure(bg=self.colors['danger'] if (self.uncertain or blocked) else self.colors['warning'])
        if active:
            self.banner_title.set('Publication incertaine — vérification manuelle requise' if self.uncertain else 'Session chargée · commit(s) local(aux) à publier')
            short=' · '.join(r['repo']+' @ '+r['commit'][:10] for r in active[:2])
            more=f' · +{len(active)-2} dépôts' if len(active)>2 else ''
            self.banner_message.set(short+more+' — '+('Aucune reprise automatique.' if self.uncertain else 'Prochaine étape : vérification du SHA et confirmation du propriétaire (privé uniquement).'))
            self.banner_btn.configure(text='Dossier de session',command=self.open_log,state='normal')
        elif choices:
            recs=[r for c in choices for r in c['pending']]
            short=' · '.join(r['repo']+' @ '+r['commit'][:10] for r in recs[:2])
            more=f' · +{len(recs)-2} dépôts' if len(recs)>2 else ''
            self.banner_title.set(f'{len(choices)} session(s) locale(s) reprenable(s)')
            extra=f' · {len(blocked)} dépôt(s) bloqué(s)' if blocked else ''
            self.banner_message.set(short+more+' — GitHub non vérifié'+extra+'.')
            self.banner_btn.configure(text='Reprendre…',command=self.resume_discovered,state='disabled' if self.busy else 'normal')
        else:
            self.banner_title.set('État local à examiner')
            parts=[]
            if blocked:parts.append(f'{len(blocked)} dépôt(s) : journal incertain ou incohérent.')
            if unmatched:parts.append(f'{len(unmatched)} dépôt(s) : référence origin/main locale en cache différente.')
            if scan.get('warnings') and not (blocked or unmatched):parts.append(f'{len(scan["warnings"])} avertissement(s) dans les journaux locaux.')
            if scan.get('scan_error'):parts.append('Recherche des sessions non concluante.')
            self.banner_message.set(' '.join(parts)+' Consulter le journal ; comparer à GitHub avant de conclure.')
            self.banner_btn.configure(text='Ouvrir les journaux',command=self.open_log,state='normal')

    def controls(self):
        active=self.active_pending();checked_repos={self.entries[s]['repo'] for s in self.checked if s in self.entries}
        blocked=checked_repos & self.pending_scan['blocked_repos'];related=self.relevant_choices()
        for b in [self.reload_btn,self.compare_btn,*self.buttons]:b.configure(state='disabled' if self.busy else 'normal')
        self.resume_btn.configure(state='disabled' if self.busy or active else 'normal')
        self.config_btn.configure(state='disabled' if self.busy or active else 'normal')
        self.all_btn.configure(state='normal' if not self.busy and any(self.selectable(s) for s in self.tree.get_children()) else 'disabled')
        self.modified_btn.configure(state='normal' if not self.busy and any(self.row_state(s)[0]=='MODIFIED' and self.selectable(s) for s in self.sync_status if s in self.entries) else 'disabled')
        self.clear_btn.configure(state='normal' if self.checked and not self.busy else 'disabled')
        if active:
            title='Publication incertaine' if self.uncertain else 'Vérifier et publier (privé)…'
            command=self.publish;enabled=not self.uncertain
        elif related:
            title='Reprendre la session…';command=self.resume_discovered;enabled=True
        elif blocked:
            title='Session à examiner';command=self.update;enabled=False
        else:
            title=f'Préparer la mise à jour ({len(self.checked)})' if self.checked else 'Préparer la mise à jour'
            command=self.update;enabled=self.catalog_ready and bool(self.checked) and all(self.selectable(s) for s in self.checked)
        self.update_btn.configure(text=title,command=command,state='normal' if enabled and not self.busy else 'disabled')
        self.inspect_selection();self.update_banner()

    def row_state(self,slug):
        r=self.entries[slug];repo=r['repo'];scan=self.pending_scan
        active=[a for a in self.active_pending() if a['repo']==repo]
        if active:
            return ('BLOCKED','Publication incertaine') if self.uncertain else ('PENDING','Session chargée')
        if repo in scan['blocked_repos']:return 'BLOCKED','Session à examiner'
        if repo in scan['by_repo']:return 'PENDING','Commit local · reprise'
        sync=self.sync_status.get(slug)
        if sync:return sync['code'],sync['label']
        if repo in scan.get('unmatched_repos',set()):return 'UNKNOWN','Écart local (cache)'
        return 'UNCOMPARED','Non comparé'

    def inspect_selection(self):
        if not hasattr(self,'inspector_title'):return
        ids=self.tree.selection()
        if len(ids)==1 and ids[0] in self.entries:
            slug=ids[0];r=self.entries[slug];code,label=self.row_state(slug)
            self.inspector_title.set(r['title']);self.inspector_state.set(label)
            self.inspect_labels[1].configure(style='CardDanger.TLabel' if code=='BLOCKED' else 'CardWarning.TLabel' if code in ('PENDING','UNKNOWN','PROFILE','DIVERGENT') else 'CardSuccess.TLabel' if code=='SAME' else 'Card.TLabel')
            paths=r['paths'];source=str(paths[0]) if len(paths)==1 else ('Absente' if not paths else f'{len(paths)} sources — ambiguïté')
            self.inspector_meta.set(f'{self.group(r)}\n\nDépôt GitHub\n{r["repo"]}\n\nSource locale\n{source}')
            self.inspector_meta.set(self.inspector_meta.get()+('\n\nPublic — lecture seule via cet Updater' if r.get('visibility')=='public' else '\n\nPrivé — publication sur confirmation'))
            self.inspector_archive.set('ZIP : '+Path(self.archives[slug]).name if slug in self.archives else 'ZIP : aucun associé')
        else:
            self.inspector_title.set(f'{len(ids)} lignes sélectionnées' if ids else 'Sélectionnez une ligne')
            self.inspector_state.set('');self.inspector_meta.set('Les cases à cocher définissent le lot de mise à jour.');self.inspector_archive.set('')
        self.inspector_text.configure(state='normal');self.inspector_text.delete('1.0','end')
        self.inspector_text.insert('1.0',self.inspector_meta.get()+('\n\n'+self.inspector_archive.get() if self.inspector_archive.get() else ''));self.inspector_text.configure(state='disabled')
        self.attach_btn.configure(state='normal' if len(ids)==1 and self.selectable(ids[0]) and not self.busy else 'disabled')
        self.detach_btn.configure(state='normal' if any(s in self.archives for s in ids) and not self.busy else 'disabled')
    def worker(self,fn,label,kind='done'):
        if self.busy:return
        self.running_kind=kind;self.busy=True;self.started=time.monotonic();self.proc_started=None;self.proc_name='';self.command_count=0
        self.status.set(label);self.progress.start(10);self.controls()
        self.log('DÉBUT — '+label)
        def run():
            try:
                with monitored_processes(self.trace,self.process_event):
                    result=fn()
                self.log('FIN — '+label)
                self.q.put((kind,result))
            except Exception as exc:
                safe=_redact(str(exc));self.log('ARRÊT : '+safe);self.q.put(('error',safe))
        threading.Thread(target=run,daemon=True).start()

    def _write_log(self,txt,kind):
        line=dt.datetime.now().strftime('%H:%M:%S')+'  '+_redact(txt);self.q.put((kind,line))
        if self.run_dir:
            try:
                with (self.run_dir/'journal.log').open('a',encoding='utf8') as f:f.write(line+'\n')
            except OSError:pass

    def log(self,txt):self._write_log(txt,'log')
    def trace(self,txt):self._write_log(txt,'trace')
    def process_event(self,event,desc):self.q.put(('command',(event,desc,time.monotonic())))

    def tick_activity(self):
        if self.busy:
            elapsed=int(time.monotonic()-(self.started or time.monotonic()))
            elapsed=max(0,elapsed)
            status='En attente de votre décision — traitement en pause' if self.waiting_review else (self.proc_name if self.proc_started is not None else 'Traitement interne')
            duration=f'  ·  commande {max(0,int(time.monotonic()-self.proc_started))} s' if self.proc_started is not None else ''
            self.activity_text.set(f'● {status}{duration}  ·  {elapsed//60:02d}:{elapsed%60:02d}  ·  {self.command_count} commandes')
            self.activity_label.configure(foreground=self.colors['warning'] if self.waiting_review else self.colors['primary'])
        else:
            self.activity_label.configure(foreground=self.colors['muted']);self.activity_text.set(f'○ Inactif  ·  {self.command_count} commandes traitées lors de la dernière opération')
        self.root.after(250,self.tick_activity)

    def copy_log(self):
        self.root.clipboard_clear();self.root.clipboard_append(self.logbox.get('1.0','end-1c'))

    def announce(self,txt):
        self.q.put(('progress',txt));self.log(txt)

    def poll(self):
        try:
            while True:
                kind,data=self.q.get_nowait()
                if kind in ('log','trace'):
                    if kind=='trace' and not self.verbose.get():continue
                    msg=data[10:].lstrip()
                    tag='command' if msg.startswith('▶') else 'ok' if msg.startswith('✓') else 'error' if msg.startswith(('!','ARRÊT')) else 'detail' if kind=='trace' else ''
                    self.logbox.configure(state='normal');self.logbox.insert('end',data+'\n',tag)
                    if int(self.logbox.index('end-1c').split('.')[0])>6000:self.logbox.delete('1.0','1000.0')
                    self.logbox.see('end');self.logbox.configure(state='disabled');continue
                if kind=='command':
                    action,desc,stamp=data
                    if action=='start':self.proc_started=stamp;self.proc_name=desc;self.command_count+=1
                    else:self.proc_started=None;self.proc_name=''
                    continue
                if kind=='progress':self.status.set(data);continue
                if kind=='prompt':
                    args,event,ans=data
                    self.waiting_review=True;self.progress.stop();self.status.set('En attente de votre décision — traitement en pause.')
                    try:ans.append(self.review(*args))
                    except Exception as exc:
                        ans.append(None);self.log('! Dialogue interrompu, décision non accordée : '+str(exc))
                    finally:
                        self.waiting_review=False
                        if self.busy:self.progress.start(10)
                        event.set()
                    continue
                if kind=='r9':
                    self.cfg['r9']=data
                    try:save_json(SETTINGS,self.cfg)
                    except OSError:self.status.set('Nouveau registre R9 créé; renseigner son chemin dans Emplacements.')
                    continue
                operation=getattr(self,'running_kind','')
                self.busy=False;self.proc_started=None;self.progress.stop()
                if kind=='catalog':
                    self.entries,self.pending_scan=data;self.catalog_ready=True;self.sync_status={}
                    self.checked.intersection_update(self.entries)
                    self.archives={s:v for s,v in self.archives.items() if s in self.entries}
                    self.status.set(f'{len(self.entries)} Kristals chargés. GitHub non comparé.')
                    self.render()
                elif kind=='pending-scan':
                    self.pending_scan,previous=data;self.status.set(previous);self.render()
                elif kind=='resume-loaded':
                    self.records=data['records'];self.published=set(data['published']);self.cfg_run=dict(data['settings']);self.run_dir=data['path'].parent;self.uncertain=False
                    self.status.set('Session chargée. Prochaine étape : vérifier les SHA et confirmer la publication privée.')
                    self.render()
                    for rec in data['pending']:
                        for slug in rec['slugs']:
                            if self.tree.exists(slug):
                                self.tree.selection_set(slug);self.tree.focus(slug);self.tree.see(slug);break
                        else:continue
                        break
                elif kind=='surface-status':
                    self.sync_status=data;self.status.set('Comparaison terminée à '+dt.datetime.now().strftime('%H:%M')+' — surfaces existantes, sans reconstruction.');self.render()
                elif kind=='error':
                    self.status.set('Interrompu — vérifier le journal et les sauvegardes.')
                    if operation=='catalog':self.catalog_ready=False
                    messagebox.showerror('Opération interrompue',data+'\n\nAucun nouvel essai automatique. Les éventuels commits locaux et sauvegardes restent en place.',parent=self.root)
                    if operation not in ('catalog','pending-scan') and not self.active_pending():self.root.after(50,self.scan_sessions)
                else:
                    self.status.set(str(data));self.log(str(data))
                    self.sync_status={};self.pending_scan={'choices':[],'by_repo':{},'warnings':[],'blocked_repos':set()}
                    self.render()
                    if not self.active_pending():self.root.after(50,self.scan_sessions)
                self.controls()
        except queue.Empty:pass
        self.root.after(100,self.poll)

    def scan_local(self,cfg,fed,entries):
        try:
            return scan_pending_sessions(cfg,Path(cfg['work']),Path(cfg['clones']),fed,entries=entries,log=self.log)
        except Exception as exc:
            self.log('! Recherche locale des sessions non concluante : '+str(exc))
            return {'choices':[],'by_repo':{},'warnings':[str(exc)],'blocked_repos':set(),'scan_error':True}

    def refresh(self):
        self.catalog_ready=False;cfg=dict(self.cfg)
        def run():
            fed=manager_module(cfg);entries=list_entries(fed,Path(cfg['registry']),Path(cfg['locals']))
            return entries,self.scan_local(cfg,fed,entries)
        self.worker(run,'Registre et sessions locales…','catalog')

    def scan_sessions(self):
        if self.busy or not self.catalog_ready:return
        cfg=dict(self.cfg);previous=self.status.get()
        def run():
            fed=manager_module(cfg);return self.scan_local(cfg,fed,self.entries),previous
        self.worker(run,'Recherche des sessions locales…','pending-scan')
    def compare_remote(self):
        if self.busy:return
        if not messagebox.askyesno('Comparaison en lecture seule','Lire les têtes main privées de tous les dépôts et comparer les surfaces locales existantes ? Aucun fetch, build, commit ou push. Les sources non prêtes sont marquées inconnues.',parent=self.root):return
        cfg=dict(self.cfg)
        def run():
            fed=manager_module(cfg);p=checked_paths(cfg,fed)
            entries=list_entries(fed,p['registry'],p['locals']);registry=fed.load_registry(p['registry']);status={}
            for repo,record in sorted(registry['repositories'].items()):
                self.announce('Comparaison distante en lecture : '+repo)
                fed._registry_remote(registry,repo);remote=fed._remote_head(repo)
                try:
                    checkout,local_head=fed._checkout(p['clones'],repo);rows,_=fed._committed(checkout,remote)
                    if set(rows)!=set(record['members']) or any(rows[s]['state_ref']!=record['members'][s]['state_ref'] for s in rows):raise RuntimeError('Routage incompatible')
                except Exception as exc:
                    self.log('Base distante non lisible dans le clone : '+repo+' — '+str(exc))
                    for slug in record['members']:status[slug]={'code':'UNKNOWN','label':'Base non disponible'}
                    time.sleep(2);continue
                for slug in record['members']:
                    if local_head!=remote:
                        status[slug]={'code':'DIVERGENT','label':'HEAD différent · examiner','remote':remote};continue
                    row=entries.get(slug,{})
                    if len(row.get('paths',[]))!=1 or row.get('identity_ok') is False:
                        status[slug]={'code':'UNKNOWN','label':'Source indisponible'};continue
                    folder=Path(row['paths'][0])
                    try:
                        audit=_source_audit(p['kit'],folder);surface=_source_ready(p['kit'],folder)
                        if audit.get('status')!='fresh' or surface.get('ready') is not True:raise RuntimeError('Discovery/surface non prête')
                        previous=rows[slug]
                        if surface.get('state_ref')!=previous['state_ref']:raise RuntimeError('Identité incompatible')
                        point='kristals/'+slug+'/'+surface['entrypoint']
                        if point!=previous['entrypoint']:code,label='PROFILE','Profil incompatible'
                        elif surface.get('surface_digest')==previous['surface_digest']:code,label='SAME','Identique (surface)'
                        else:code,label='MODIFIED','Surface modifiée'
                        status[slug]={'code':code,'label':label,'remote':remote}
                    except Exception as exc:
                        self.log(slug+' : comparaison non concluante — '+str(exc))
                        status[slug]={'code':'UNKNOWN','label':'À reconstruire / vérifier','remote':remote}
                time.sleep(2)
            return status
        self.worker(run,'Lecture des têtes GitHub et surfaces…','surface-status')
    def select_modified(self):
        if not self.busy:
            self.checked.update(s for s in self.sync_status if s in self.entries and self.row_state(s)[0]=='MODIFIED' and self.selectable(s));self.render()

    def group(self,row):return ' · '.join(GROUPS_FR.get(g,g) for g in row.get('categories',[]) or [row['group']])
    def source_available(self,s):return s in self.entries and len(self.entries[s]['paths'])==1 and self.entries[s].get('identity_ok',True)
    def selectable(self,s):return self.source_available(s) and self.entries[s].get('visibility','private')=='private'
    def render(self):
        if not hasattr(self,'tree'):return
        prev=self.tree.selection();focus=self.tree.focus();scroll=self.tree.yview();xscroll=self.tree.xview();children=self.tree.get_children()
        if children:self.tree.delete(*children)
        q=self.search.get().strip().casefold();rows=list(self.entries.values());f=self.state_filter.get()
        rows.sort(key=lambda r:(self.group(r).casefold(),r['title'].casefold()) if self.sort.get()=='Par groupe GitHub' else ('',r['title'].casefold()))
        visible=0
        for r in rows:
            slug=r['slug'];group=self.group(r);code,label=self.row_state(slug)
            if q and q not in ' '.join([slug,r['title'],group,r['repo'],r.get('visibility','private')]).casefold():continue
            source='Disponible' if self.source_available(slug) else ('Absente' if not r['paths'] else 'Doublon' if len(r['paths'])>1 else 'Identité !')
            if f=='Surfaces modifiées' and code!='MODIFIED':continue
            if f=='Commits en attente' and code!='PENDING':continue
            if f=='À examiner' and code not in ('BLOCKED','UNKNOWN','PROFILE','DIVERGENT') and source=='Disponible':continue
            if f=='Cochés' and slug not in self.checked:continue
            if f=='Dépôts privés' and r.get('visibility')!='private':continue
            if f=='Dépôts publics' and r.get('visibility')!='public':continue
            tags=tuple(t for t,on in [('checked',slug in self.checked),('blocked',source!='Disponible' or code=='BLOCKED'),('pending',code=='PENDING'),('modified',code=='MODIFIED')] if on)
            self.tree.insert('','end',iid=slug,values=('—' if r.get('visibility')=='public' else '☑' if slug in self.checked else '☐',r['title'],'Public' if r.get('visibility')=='public' else 'Privé',label,source,group,r['repo'],Path(self.archives[slug]).name if slug in self.archives else '—'),tags=tags);visible+=1
        for slug in prev:
            if self.tree.exists(slug):self.tree.selection_add(slug)
        if focus and self.tree.exists(focus):self.tree.focus(focus)
        if scroll:self.tree.yview_moveto(scroll[0])
        if xscroll:self.tree.xview_moveto(xscroll[0])
        self.count.set(f'{visible}/{len(rows)} affichés   ·   {len(self.checked)} cochés')
        self.controls()
    def toggle(self,s,render=True):
        if s in self.checked:self.checked.remove(s)
        elif self.selectable(s):self.checked.add(s)
        else:self.status.set('Dépôt public : publication contrôlée séparément.' if s in self.entries and self.entries[s].get('visibility')=='public' else 'Corriger la source absente, ambiguë ou incompatible.')
        if render:self.render()
    def click(self,event):
        if self.busy:return 'break'
        s=self.tree.identify_row(event.y)
        if s and self.tree.identify_column(event.x)=='#1':
            self.tree.selection_set(s);self.tree.focus(s);self.toggle(s);return 'break'
    def space(self,event):
        if not self.busy:
            for s in self.tree.selection():self.toggle(s,False)
            self.render()
        return 'break'
    def select_all(self):
        if not self.busy:self.checked.update(s for s in self.tree.get_children() if self.selectable(s));self.render()
    def clear(self):
        if not self.busy:self.checked.clear();self.render()
    def attach(self):
        ids=self.tree.selection()
        if len(ids)!=1 or not self.selectable(ids[0]):messagebox.showinfo('Associer ZIP','Sélectionnez une seule ligne avec source disponible (puis associez son ZIP).',parent=self.root);return
        slug=ids[0];p=filedialog.askopenfilename(parent=self.root,title='ZIP complet pour '+slug,filetypes=[('Archives ZIP','*.zip')])
        if p:self.archives[slug]=p;self.checked.add(slug);self.render()
    def detach(self):
        for s in self.tree.selection():self.archives.pop(s,None)
        self.render()
    def review(self,title,intro,detail,confirm,retire=False,publication=False):
        # The approval exchange is deliberately unchanged: True for local copy,
        # an explicit timestamped decision for publication, None for deferral.
        # The external private gate is still the only qualification authority.
        previous_focus=self.root.focus_get()
        win=tk.Toplevel(self.root);win.withdraw();win.title(title);win.transient(self.root)
        ans=[None];ok=tk.BooleanVar(master=win,value=False);typed=tk.StringVar(master=win,value='')
        styles=ttk.Style(self.root)
        colors=globals().get('UI_PALETTE',{})
        ink=colors.get('text') or styles.lookup('TLabel','foreground') or 'black'
        surface=colors.get('surface') or styles.lookup('Treeview','fieldbackground') or 'white'
        line=colors.get('controlLine') or styles.lookup('TEntry','bordercolor') or ink
        brand=colors.get('brand') or styles.lookup('Accent.TButton','background') or ink
        warning=colors.get('warning',ink);danger=colors.get('danger',ink)
        selection=colors.get('selection') or styles.lookup('Treeview','background',('selected',)) or brand
        onselection=colors.get('text') or styles.lookup('Treeview','foreground',('selected',)) or ink
        muted=colors.get('muted') or ink

        box=ttk.Frame(win,padding=(20,16,20,14));box.grid(row=0,column=0,sticky='nsew')
        win.columnconfigure(0,weight=1);win.rowconfigure(0,weight=1)
        box.columnconfigure(0,weight=1);box.rowconfigure(3,weight=1)

        heading=ttk.Frame(box);heading.grid(row=0,column=0,sticky='ew',pady=(0,8))
        heading.columnconfigure(0,weight=1)
        headline=ttk.Label(heading,text=title,font=('Segoe UI',18,'bold'),foreground=ink)
        headline.grid(row=0,column=0,sticky='ew')
        ttk.Label(heading,text='En attente de votre décision • Traitement en pause',font=('Segoe UI',10,'bold'),foreground=warning).grid(row=1,column=0,sticky='w',pady=(3,4))
        if intro.startswith('EN ATTENTE DE VOTRE AUTORISATION • '):
            context=intro.split(' • ',1)[1]
        else:
            context=intro
        explanation=ttk.Label(heading,text=context,justify='left',wraplength=900)
        explanation.grid(row=2,column=0,sticky='ew')
        if retire:
            ttk.Label(heading,text='Attention : vérifiez chaque retrait (−).',foreground=danger,font=('Segoe UI',10,'bold')).grid(row=3,column=0,sticky='w',pady=(3,0))

        lines=detail.splitlines()
        if publication:
            sha_count=sum(s.startswith('  SHA exact : ') for s in lines)
            path_count=sum(s.startswith('    ') for s in lines)
            summary=f'{sha_count} commit(s) exact(s) • {path_count} chemin(s) modifié(s) • contrôles privés vérifiés'
        else:
            total=lines[0] if lines and lines[0].startswith('TOTAL : ') else ''
            summary=total.removeprefix('TOTAL : ') if total else 'Plan de copie et de commit'
        summary_label=ttk.Label(box,text=summary,foreground=ink,font=('Segoe UI',10,'bold'),justify='left',wraplength=900)
        summary_label.grid(row=1,column=0,sticky='ew',pady=(3,5))

        tools=ttk.Frame(box);tools.grid(row=2,column=0,sticky='ew',pady=(0,6))
        tools.columnconfigure(1,weight=1)
        ttk.Label(tools,text='Rechercher').grid(row=0,column=0,sticky='w',padx=(0,6))
        needle=tk.StringVar(master=win)
        entry=ttk.Entry(tools,textvariable=needle)
        entry.grid(row=0,column=1,sticky='ew',padx=(0,5))
        find_status=tk.StringVar(master=win,value='Ctrl+F : rechercher dans les détails')
        ttk.Label(tools,textvariable=find_status,foreground=muted).grid(row=1,column=0,columnspan=5,sticky='w',pady=(3,0))

        # Keep the complete, original text intact. Search never filters, hides,
        # reorders or truncates paths, full SHAs, plan tokens or receipt IDs.
        area=ttk.Frame(box);area.grid(row=3,column=0,sticky='nsew')
        area.rowconfigure(0,weight=1);area.columnconfigure(0,weight=1)
        text=tk.Text(area,wrap='none',font=('Consolas',10),bg=surface,fg=ink,
                     selectbackground=selection,selectforeground=onselection,
                     relief='flat',borderwidth=0,highlightthickness=1,
                     highlightbackground=line,highlightcolor=brand,padx=10,pady=8,
                     height=9,width=40,takefocus=True)
        text.insert('1.0',detail)
        text.tag_configure('review_header',font=('Consolas',10,'bold'),foreground=ink)
        text.tag_configure('review_retire',foreground=danger)
        text.tag_configure('review_find',background=selection,foreground=onselection,underline=True)
        # Group contiguous tagged lines to limit interpreter round trips for large plans.
        start=1;lasttag=None
        for i,s in enumerate(lines+[''],1):
            tag='review_retire' if s.startswith('    − ') else ('review_header' if s and not s.startswith(' ') else None)
            if tag!=lasttag:
                if lasttag:text.tag_add(lasttag,f'{start}.0',f'{i}.0')
                lasttag=tag;start=i
        text.configure(state='disabled');text.see('1.0')
        ys=ttk.Scrollbar(area,orient='vertical',command=text.yview)
        xs=ttk.Scrollbar(area,orient='horizontal',command=text.xview)
        text.configure(yscrollcommand=ys.set,xscrollcommand=xs.set)
        text.grid(row=0,column=0,sticky='nsew');ys.grid(row=0,column=1,sticky='ns')
        xs.grid(row=1,column=0,sticky='ew')
        match=[None];match_end=[None]
        def reset_search(*_):
            text.tag_remove('review_find','1.0','end');match[0]=None;match_end[0]=None
            find_status.set('Entrée : résultat suivant' if needle.get() else 'Ctrl+F : rechercher dans les détails')
        needle.trace_add('write',reset_search)
        def find(backwards=False):
            term=needle.get()
            if not term:
                entry.focus_set();return 'break'
            pos=match[0] if backwards and match[0] else match_end[0] if not backwards and match_end[0] else ('end-1c' if backwards else '1.0')
            # Text.search wraps by default without a stopindex; a backward
            # search starts before its index, while forward includes it.
            count=tk.IntVar(master=win)
            found=text.search(term,pos,backwards=backwards,exact=True,nocase=True,count=count)
            text.tag_remove('review_find','1.0','end')
            if not found:
                match[0]=None;match_end[0]=None;find_status.set('Aucun résultat.')
                return 'break'
            match[0]=found;match_end[0]=text.index(f'{found}+{count.get()}c')
            text.tag_add('review_find',match[0],match_end[0]);text.see(match[0])
            find_status.set(f'Résultat — ligne {found.split(".")[0]} sur {len(lines)}')
            return 'break'
        def copy_details():
            try:
                self.root.clipboard_clear();self.root.clipboard_append(detail)
            except tk.TclError:
                find_status.set('Presse-papiers indisponible.')
            else:
                find_status.set('Détails complets copiés.')
        ttk.Button(tools,text='Précédent',command=lambda:find(True)).grid(row=0,column=2,padx=(0,4))
        ttk.Button(tools,text='Suivant',command=find).grid(row=0,column=3,padx=(0,8))
        ttk.Button(tools,text='Copier les détails',command=copy_details).grid(row=0,column=4)
        win.bind('<Control-f>',lambda e:(entry.focus_set(),entry.select_range(0,'end'),'break')[-1])
        entry.bind('<Return>',lambda e:find())
        entry.bind('<Shift-Return>',lambda e:find(True))
        def select_details(event=None):
            text.tag_add('sel','1.0','end-1c');return 'break'
        text.bind('<Control-a>',select_details)

        # The decision lives in a fixed footer, never below the scrolled list.
        footer=ttk.Frame(box);footer.grid(row=4,column=0,sticky='ew',pady=(12,0));footer.columnconfigure(0,weight=1)
        ttk.Separator(footer,orient='horizontal').grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,9))
        if publication:
            decision_label='Je confirme la publication privée des SHA exacts et des demandes affichées.'
            next_note='Différer conserve les commits locaux ; aucun push ne sera effectué.'
        elif retire:
            decision_label='J’autorise les retraits listés, la copie locale et les commits de ces seuls Kristals.'
            next_note='Annuler conserve les candidats, sans copie dans les clones ni publication.'
        else:
            decision_label='J’ai vérifié le plan et j’autorise les copies et les commits de ces seuls Kristals.'
            next_note='Annuler conserve les candidats, sans copie dans les clones ni publication.'
        checkbox=ttk.Checkbutton(footer,text=decision_label,variable=ok)
        checkbox.grid(row=1,column=0,columnspan=2,sticky='w',pady=(0,6))
        if publication:
            confirm_row=ttk.Frame(footer);confirm_row.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(0,6))
            ttk.Label(confirm_row,text='Saisir PUBLIER pour confirmer les SHA exacts :').pack(side='left',padx=(0,8))
            ttk.Entry(confirm_row,textvariable=typed,width=13).pack(side='left')
        decision_status=tk.StringVar(master=win)
        ttk.Label(footer,textvariable=decision_status,foreground=warning,justify='left').grid(row=3,column=0,columnspan=2,sticky='w',pady=(0,4))
        bar=ttk.Frame(footer);bar.grid(row=4,column=0,columnspan=2,sticky='ew')
        note=ttk.Label(bar,text=next_note,foreground=muted,wraplength=440,justify='left')
        note.pack(side='left',fill='x',expand=True,padx=(0,12))
        def cancel(event=None):
            win.destroy();return 'break'
        def accept():
            if not ok.get() or (publication and typed.get().strip()!='PUBLIER'):
                return
            ans[0]={'operator_confirmed':True,'time':dt.datetime.now(dt.timezone.utc).isoformat()} if publication else True
            win.destroy()
        primary=ttk.Button(bar,text=confirm,style='Accent.TButton',command=accept,state='disabled')
        primary.pack(side='right')
        ttk.Button(bar,text='Différer' if publication else 'Annuler',command=cancel).pack(side='right',padx=(0,8))
        def sync_decision(*_):
            checked=bool(ok.get());phrase=not publication or typed.get().strip()=='PUBLIER'
            primary.configure(state='normal' if checked and phrase else 'disabled')
            decision_status.set('Validation prête : utilisez le bouton pour confirmer.' if checked and phrase else ('Saisissez PUBLIER pour poursuivre.' if checked else 'Cochez la confirmation pour poursuivre.'))
        ok.trace_add('write',sync_decision);typed.trace_add('write',sync_decision);sync_decision()
        def reflow(event):
            if event.widget is box:
                width=max(300,event.width-44)
                headline.configure(wraplength=width)
                explanation.configure(wraplength=width)
                summary_label.configure(wraplength=width)
                # The footer's text wraps to keep the buttons available.
                note.configure(wraplength=max(170,width-370))
                # ttk checkbuttons have no wraplength option. At tighter widths
                # insert a visual line break in the same confirmation wording.
                caption=decision_label
                if width<840:
                    for part in (' et des demandes',' et les commits',' et j’autorise'):
                        if part in caption:
                            caption=caption.replace(part,'\n'+part.lstrip(),1);break
                if checkbox.cget('text')!=caption:checkbox.configure(text=caption)
        box.bind('<Configure>',reflow)
        win.protocol('WM_DELETE_WINDOW',cancel);win.bind('<Escape>',cancel)
        win.update_idletasks()
        sw,sh=win.winfo_screenwidth(),win.winfo_screenheight()
        width=min(1060,sw-60);height=min(730,sh-90)
        min_w=min(800,width);min_h=min(560,height)
        win.minsize(min_w,min_h)
        x=self.root.winfo_rootx()+max(0,(self.root.winfo_width()-width)//2)
        y=self.root.winfo_rooty()+max(0,(self.root.winfo_height()-height)//2)
        # Center on the parent, then keep the window on the visible desktop.
        if 0<=self.root.winfo_rootx()<sw and 0<=self.root.winfo_rooty()<sh:
            x=max(0,min(x,sw-width));y=max(0,min(y,sh-height-45))
            win.geometry(f'{width}x{height}+{x}+{y}')
        else:
            # Let Windows position a transient on an auxiliary monitor.
            win.geometry(f'{width}x{height}')
        if self.root.state()=='iconic':self.root.deiconify()
        win.deiconify();win.lift();win.update_idletasks()
        # Do not wait_visibility(): when the parent was minimized during a
        # command, a visibility event can be delayed indefinitely.
        try:win.grab_set()
        except tk.TclError:win.after_idle(lambda:win.grab_set() if win.winfo_viewable() else None)
        text.focus_set()
        try:
            self.root.wait_window(win)
        finally:
            if previous_focus:
                try:
                    if previous_focus.winfo_exists():previous_focus.focus_set()
                except tk.TclError:pass
        return ans[0]
    def ask(self,*args):
        event=threading.Event();ans=[];self.q.put(('prompt',(args,event,ans)));event.wait();return ans[0] if ans else None
    def save_session(self):
        if self.run_dir:save_json(self.run_dir/'session.json',dict(format='kristal-updater-session/1',settings=self.cfg_run,records=self.records,published=sorted(self.published),publication_uncertain=self.uncertain,qualification='NOT_EVALUATED_BY_UPDATER'))
    def update(self):
        if self.busy or any(r.get('commit') and r['repo'] not in getattr(self,'published',set()) for r in getattr(self,'records',[])):return
        pending=getattr(self,'pending_scan',{})
        if any(self.entries[s]['repo'] in (set(pending.get('by_repo',{}))|pending.get('blocked_repos',set())) for s in self.checked if s in self.entries):
            messagebox.showwarning('Session locale','Reprendre ou examiner la session locale existante avant de préparer un nouveau lot pour ce dépôt.',parent=self.root);return
        selected=sorted(self.checked)
        if not selected or not all(self.selectable(s) for s in selected):messagebox.showinfo('Sélection','Cochez un ou plusieurs Kristals disponibles (colonne ✓).',parent=self.root);return
        archives={s:self.archives[s] for s in selected if s in self.archives}
        if not messagebox.askyesno('Préparer la mise à jour',f'{len(selected)} Kristal(s) — {len(archives)} ZIP associé(s).\n\nAutoriser les lectures GitHub privées, les remplacements par ZIP avec sauvegarde si associés, la vérification et régénération locale des builds, et le diagnostic ?\nAucun push sans autorisation séparée.',parent=self.root):return
        cfg=dict(self.cfg);self.cfg_run=cfg;self.records=[];self.published=set();self.uncertain=False;self.run_dir=None
        def run():
            import time
            fed=manager_module(cfg);p=checked_paths(cfg,fed);data=list_entries(fed,p['registry'],p['locals']);index=fed.load_registry(p['registry']);groups=fed.route(p['registry'],selected)
            for repo in groups:
                fed.require_private_route(index,repo)
            if index.get('format')=='koa.manager.github-federation-registry/2.0' and 'r9' in p:
                raise RuntimeError('R9 historique incompatible avec le registre v2 : désactiver R9 dans Emplacements.')
            if 'r9' in p:
                r9=importlib.import_module('kristal_manager.current_federation').load(p['r9'])
                for repo in groups:
                    if {s:m['state_ref'] for s,m in r9['repositories'][repo]['members'].items()}!={s:m['state_ref'] for s,m in index['repositories'][repo]['members'].items()}:raise RuntimeError('Registres v1 et R9 incompatibles : '+repo)
            p['work'].mkdir(parents=True,exist_ok=True);self.run_dir=p['work']/('update-'+dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]);self.run_dir.mkdir();self.save_session();self.log('Session : '+str(self.run_dir))
            for s in selected:
                if s not in data or len(data[s]['paths'])!=1:raise RuntimeError('Source absente ou ambiguë : '+s)
                _source_identity(data[s]['paths'][0],s,data[s]['state_ref'])
            for repo in groups:
                self.announce('Précontrôles privés : '+repo);preflight_repo(fed,p['clones'],repo,index['repositories'][repo]['members'],self.log);time.sleep(2)
            for s in selected:
                row=data[s];folder=Path(row['paths'][0]);self.announce('Source / build / diagnostic : '+s)
                if s in archives:backup=replace_from_zip(Path(archives[s]),folder,s,row['state_ref'],self.run_dir,self.log);self.log('Sauvegarde : '+str(backup))
                report=validate_workspace(p['manager'],p['kit'],folder,self.run_dir,self.log);save_json(self.run_dir/('diagnostic-'+s+'.json'),report)
            self.announce('Inventaire Manager…');inv=importlib.import_module('kristal_manager.unified.service').inventory(p['locals']);save_json(self.run_dir/'inventory.json',inv)
            self.announce('Génération des candidats privés…');candidates=self.run_dir/'candidats';result=fed.stage(p['registry'],p['locals'],p['kit'],candidates,selected,write=True);save_json(self.run_dir/'candidats.json',result)
            plans={}
            for repo,slugs in groups.items():self.announce('Prévisualisation : '+repo);plans[repo]=fed.local_sync(p['registry'],p['clones'],candidates/repo,repo,slugs)
            save_json(self.run_dir/'plans.json',plans)
            continuity=importlib.import_module('kristal_manager.publication_continuity')
            for repo,plan in plans.items():
                report=plan.get('publication_continuity')
                if not isinstance(report,dict):raise RuntimeError('Manager non corrigé : rapport de continuité absent.')
                save_json(self.run_dir/('continuity-'+repo+'.json'),report)
                continuity.assert_continuity(report)
            total_retire=sum(x['retire_count'] for x in plans.values())
            total_copy=sum(len(q['copy_or_update']) for x in plans.values() for q in x['projects'])
            ok=self.ask('Approuver la copie et les commits',f'EN ATTENTE DE VOTRE AUTORISATION • {total_copy} copies/mises à jour et {total_retire} retraits. Vérifiez les fichiers exacts. Les autres Kristals sont préservés. Ce plan ne publie rien.',plan_text(plans),'Appliquer et créer les commits',bool(total_retire),False)
            if not ok:return 'Candidats conservés. Aucune copie dans les clones ni publication.'
            for repo,slugs in groups.items():
                self.announce('Copie contrôlée et commit local : '+repo)
                rec=apply_and_commit(fed,p['registry'],p['clones'],candidates/repo,repo,slugs,plans[repo],bool(plans[repo]['retire_count']),self.log);self.records.append(rec);self.save_session();time.sleep(2)
            if not any(r.get('commit') for r in self.records):return 'Aucune modification Git à publier.'
            return self.publish_phase(p,fed)
        self.worker(run,'Préparation du lot…')
    def publish_phase(self,p,fed):
        import time
        pending=[r for r in self.records if r.get('commit') and r['repo'] not in self.published]
        if not pending:return 'Aucun commit en attente.'
        gate=importlib.import_module('kristal_manager.private_owner_gate')
        requests={}
        for rec in pending:
            self.announce('Contrôle du commit exact : '+rec['repo'])
            request=gate.request_for_commit(fed,p['clones'],rec,p['registry'],protected_roots=(p['locals'],p['work']))
            filename=rec['repo']+'-'+rec['commit']+'.json'
            save_json(self.run_dir/'publication-requests'/filename,request);requests[rec['repo']]=request
        detail=commit_text(pending)+'\nDEMANDES PRIVÉES VALIDÉES TECHNIQUEMENT — AUCUNE QUALIFICATION INDÉPENDANTE\n'
        for repo,v in requests.items():
            detail+=repo+'\n  Demande : '+v['request_digest']+'\n\n'
        auth=self.ask('Publication privée — décision du propriétaire','Les SHA exacts, la continuité, le périmètre et la visibilité privée ont été contrôlés. Vérifiez la décision. La confirmation autorise uniquement ce push privé, sans qualification officielle ni diffusion publique.',detail,'Autoriser et pousser les SHA exacts',False,True)
        if not isinstance(auth,dict) or auth.get('operator_confirmed') is not True:return 'Commits locaux conservés. Aucune publication.'
        confirmations={repo:{'decision':gate.DECISION,'request_digest':v['request_digest']} for repo,v in requests.items()}
        save_json(self.run_dir/('autorisation-'+uuid.uuid4().hex[:8]+'.json'),dict(decision=auth,commits=pending,owner_confirmations=confirmations,qualification_verification='NOT_ESTABLISHED',publication_policy='PRIVATE_OWNER_CONFIRMATION'))
        for rec in pending:
            self.announce('Publication privée : '+rec['repo'])
            def before_push():
                self.uncertain=True;self.save_session()
            result=publish_exact(fed,p['clones'],rec,requests[rec['repo']]['request_digest'],self.log,registry=p['registry'],owner_confirmation=confirmations[rec['repo']],before_push=before_push,protected_roots=(p['locals'],p['work']))
            save_json(self.run_dir/('push-'+rec['repo']+'.json'),result)
            self.published.add(rec['repo']);self.uncertain=False;self.save_session();time.sleep(2)
        active_cfg=getattr(self,'cfg',{})
        if 'r9' in p and str(p['registry'])==active_cfg.get('registry') and fed.load_registry(p['registry']).get('format')=='koa.manager.github-federation-registry/1.0':
            self.announce('Capture nouvelle génération R9 — 45 hôtes…')
            current=importlib.import_module('kristal_manager.current_federation');out=p['r9'].parent/('current-federation-'+dt.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.json')
            current.capture(p['clones'],out,previous=p['r9'],remote=True);self.log('Nouveau registre R9 : '+str(out));self.q.put(('r9',str(out)))
        return f'Publié et vérifié : {len(self.published)} dépôt(s) privé(s). Journal : {self.run_dir}'
    def publish(self):
        if self.busy or self.uncertain or not self.cfg_run:return
        cfg=dict(self.cfg_run)
        def run():
            fed=manager_module(cfg);return self.publish_phase(checked_paths(cfg,fed),fed)
        self.worker(run,'Contrôle de publication…')
    def resume_discovered(self):
        if self.busy or self.active_pending():return
        choices=self.relevant_choices() or self.pending_scan['choices']
        if not choices:return
        if len(choices)==1:self.load_resume(choices[0]['path']);return
        win=tk.Toplevel(self.root);win.title('Reprendre une session locale');win.transient(self.root);win.geometry('850x420');win.minsize(650,300)
        body=ttk.Frame(win,padding=16);body.pack(fill='both',expand=True)
        ttk.Label(body,text='Choisir une session',style='Section.TLabel').pack(anchor='w')
        ttk.Label(body,text='Les SHA locaux seront revalidés. Aucune publication à cette étape.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        lst=tk.Listbox(body,selectmode='browse',font=('Segoe UI',10),bg=self.colors['surface'],fg=self.colors['ink'],selectbackground=self.colors['primary'],selectforeground='white',activestyle='none')
        lst.pack(fill='both',expand=True)
        for choice in choices:
            lst.insert('end',choice['path'].parent.name+' — '+', '.join(r['repo']+' @ '+r['commit'][:10] for r in choice['pending']))
        lst.selection_set(0)
        def choose():
            ids=lst.curselection()
            if ids:
                path=choices[ids[0]]['path'];win.destroy();self.load_resume(path)
        bar=ttk.Frame(body);bar.pack(fill='x',pady=(10,0))
        ttk.Button(bar,text='Reprendre',style='Accent.TButton',command=choose).pack(side='right')
        ttk.Button(bar,text='Annuler',command=win.destroy).pack(side='right',padx=6)
        win.bind('<Escape>',lambda e:win.destroy());lst.bind('<Double-1>',lambda e:choose());win.grab_set();lst.focus_set()

    def load_resume(self,path):
        if self.busy or self.active_pending():return
        cfg=dict(self.cfg)
        def run():
            fed=manager_module(cfg);p=checked_paths(cfg,fed)
            choice=validate_pending_session(path,cfg,p['work'],p['clones'],fed,entries=self.entries)
            self.log('Session locale revalidée : '+str(choice['path']))
            return choice
        self.worker(run,'Vérification locale de la session…','resume-loaded')

    def resume(self):
        if self.busy or self.active_pending():return
        f=filedialog.askopenfilename(parent=self.root,title='Choisir session.json dans le dossier des sessions',initialdir=self.cfg['work'],filetypes=[('Sessions JSON','*.json')])
        if f:self.load_resume(Path(f))
    def open_log(self):
        p=self.run_dir or Path(self.cfg['work'])
        if not p.exists():messagebox.showinfo('Journal','Aucune session créée.',parent=self.root);return
        try:os.startfile(str(p))
        except (OSError,AttributeError):messagebox.showinfo('Journal',str(p),parent=self.root)
    def close(self):
        if self.busy:messagebox.showwarning('Opération en cours','Attendez la fin de la phase : ne fermez pas pendant une copie ou un push.',parent=self.root);return
        if any(r.get('commit') and r['repo'] not in self.published for r in self.records):
            if not messagebox.askyesno('Commits locaux','Des commits restent locaux. Quitter ? La session est conservée.',parent=self.root):return
        self.root.destroy()

def main():
    root=tk.Tk();App(root);root.mainloop()

if __name__=='__main__':main()
