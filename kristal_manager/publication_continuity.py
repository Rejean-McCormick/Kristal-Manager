"""Exact private GitHub continuity observations; never a qualification or grant."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .core import ManagerError
from .publication_stage import _canonical, _hash, SLUG

FORMAT = 'kristal.github-publication-continuity/1.0'
BATCH = 'kristal.github-publication-continuity-batch/1.0'
OID = re.compile(r'^[a-f0-9]{40}$')
REPO = re.compile(r'^[\w.-]+/[\w.-]+$', re.ASCII)
MAX_META = 16 * 1024 * 1024
MAX_MEMBER = 256 * 1024 * 1024
WINDOWS_RESERVED = re.compile(r'^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', re.I)


def _require(ok, message):
    if not ok:
        raise ManagerError(message)


def _git_bytes(root, *args, input=None, timeout=120):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')
    for key in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE','GIT_COMMON_DIR','GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES','GIT_REPLACE_REF_BASE'):
        env.pop(key, None)
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    try:
        r = subprocess.run(['git','-C',str(root),*args],input=input,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                           env=env,timeout=timeout,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ManagerError('Lecture Git de continuité indisponible; aucune publication.') from exc
    _require(r.returncode == 0, 'Lecture Git de continuité refusée : '+args[0])
    return r.stdout


def _text(root, *args):
    try:
        return _git_bytes(root,*args).decode('utf-8','strict').strip()
    except UnicodeError as exc:
        raise ManagerError('Métadonnées Git non UTF-8; continuité non établie.') from exc


def _json_bytes(data):
    _require(len(data) <= MAX_META, 'Métadonnée de continuité trop volumineuse.')
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError('duplicate JSON key')
            out[key] = value
        return out
    try:
        value = json.loads(data.decode('utf-8','strict'),object_pairs_hook=unique)
    except (ValueError, UnicodeError) as exc:
        raise ManagerError('Métadonnée de continuité JSON invalide.') from exc
    _require(isinstance(value,dict),'Objet JSON de continuité requis.')
    return value


def _parse_tree(data, *, recursive=False):
    rows={}
    try:
        for raw in data.split(b'\0'):
            if not raw:
                continue
            left,right=raw.split(b'\t',1)
            mode,kind,oid,size=left.decode('ascii').split()
            path=right.decode('utf-8','strict')
            _require(path not in rows and OID.fullmatch(oid),'Arbre Git non canonique.')
            if kind == 'tree' and not recursive:
                _require(mode=='040000' and size=='-','Répertoire Git invalide.')
                n=None
            else:
                _require(kind=='blob' and mode in ('100644','100755'),'Lien ou objet Git non ordinaire.')
                n=int(size)
                _require(n>=0,'Taille Git invalide.')
            rows[path]={'oid':oid,'mode':mode,'kind':kind,'size':n}
    except (UnicodeError, ValueError) as exc:
        raise ManagerError('Arbre Git de continuité illisible.') from exc
    return rows


def _safe_relative(name):
    from .private_collection_sync import _rel
    path=_rel(name)
    for piece in path.parts:
        _require(not WINDOWS_RESERVED.match(piece) and not piece.endswith(('.', ' '))
                 and not any(ord(c)<32 or c in '<>"|?*' for c in piece),
                 'Chemin Git non portable pour la continuité : '+name)
    return path


def _index(root, commit):
    _require(isinstance(commit,str) and OID.fullmatch(commit),'SHA de commit exact requis.')
    _require(_text(root,'cat-file','-t',commit)=='commit','La révision ne désigne pas un commit.')
    roots=_parse_tree(_git_bytes(root,'ls-tree','-l','-z',commit+':kristals'))
    meta=roots.pop('index.json',None)
    _require(meta and meta['kind']=='blob' and meta['size']<=MAX_META,'Index commité absent/invalide.')
    raw=_git_bytes(root,'cat-file','blob',meta['oid'])
    _require(len(raw)==meta['size'],'Taille index Git incohérente.')
    idx=_json_bytes(raw)
    rows=idx.get('kristals')
    _require(idx.get('format')=='kristal.github-collection-index/1.0' and isinstance(rows,list)
             and type(idx.get('count')) is int and idx['count']==len(rows),'Index commité invalide.')
    _require(idx.get('index_digest')==_hash(_canonical({'format':idx['format'],'kristals':rows})),
             'Empreinte index commité invalide.')
    by={}
    for row in rows:
        _require(isinstance(row,dict) and isinstance(row.get('slug'),str)
                 and SLUG.fullmatch(row['slug']) and row.get('path')=='kristals/'+row['slug'],
                 'Identité de membre commité invalide.')
        _require(row['slug'].casefold() not in {s.casefold() for s in by},'Membre commité dupliqué.')
        by[row['slug']]=row
    _require(rows==sorted(rows,key=lambda x:(x['slug'].encode('utf8'),x['path'].encode('utf8'))),
             'Ordre de l’index commité invalide.')
    _require(set(roots)==set(by) and all(x['kind']=='tree' for x in roots.values()),
             'Racines Git et membres de l’index commité différents.')
    return by,roots,_hash(raw)


def _batch_blobs(root, files):
    """Read exact object bytes in one bounded invocation; no checkout/filter."""
    total=sum(x['size'] for x in files.values())
    _require(total<=MAX_MEMBER,'Surface Git supérieure à la limite de vérification locale (256 MiB).')
    ordered=list(files.items())
    _require(bool(ordered),'Surface Git vide.')
    raw=_git_bytes(root,'cat-file','--batch',input=b''.join(x['oid'].encode('ascii')+b'\n' for _,x in ordered))
    cursor=0
    for path,item in ordered:
        end=raw.find(b'\n',cursor)
        _require(end>=0,'Réponse Git blob incomplète.')
        expected=(item['oid']+' blob '+str(item['size'])).encode('ascii')
        _require(raw[cursor:end]==expected,'Identité/taille blob Git incohérente.')
        start=end+1
        stop=start+item['size']
        _require(stop<len(raw) and raw[stop:stop+1]==b'\n','Flux Git blob incomplet.')
        yield path,raw[start:stop]
        cursor=stop+1
    _require(cursor==len(raw),'Objets Git surnuméraires.')


def _selected_committed(root, commit, slugs):
    """Validate committed selected surfaces via the existing collection validator."""
    from .private_collection_sync import _validate_collection
    rows,trees,index_sha=_index(root,commit)
    _require(slugs and len(set(slugs))==len(slugs) and set(slugs)<=set(rows),
             'Adoption initiale non observée ou sélection Git ambiguë; décision propriétaire distincte requise.')
    hashes={}
    modes={}
    manifests={}
    with tempfile.TemporaryDirectory(prefix='kristal-continuity-') as td:
        temp=Path(td)
        container=temp/'kristals'
        container.mkdir()
        chosen=[rows[slug] for slug in sorted(slugs)]
        index={'format':'kristal.github-collection-index/1.0','kristals':chosen}
        index={**index,'count':len(chosen),'index_digest':_hash(_canonical(index))}
        (container/'index.json').write_text(json.dumps(index,ensure_ascii=False),encoding='utf8')
        for slug in sorted(slugs):
            member=container/slug
            member.mkdir()
            files=_parse_tree(_git_bytes(root,'ls-tree','-r','-l','-z',trees[slug]['oid']),recursive=True)
            _require(len(files)==len({name.casefold() for name in files}),'Collision Windows dans les blobs Git.')
            paths={name:_safe_relative(name) for name in files}
            manifest=files.get('.kristal/sync-manifest.json')
            _require(manifest and manifest['size']<=MAX_META,'Manifeste commité absent/invalide.')
            hashes[slug]={}
            modes[slug]={name:x['mode'] for name,x in files.items()}
            for name,blob in _batch_blobs(root,files):
                if name=='.kristal/sync-manifest.json':
                    manifests[slug]=_json_bytes(blob)
                target=member.joinpath(*paths[name].parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(blob)
                hashes[slug][name]=_hash(blob)
        _validate_collection(temp)
    return rows,trees,index_sha,manifests,hashes,modes


def _endpoint(manifest, commit):
    files=[]
    for item in manifest['files']:
        _require(isinstance(item.get('role'),str) and bool(item['role']),'Rôle de fichier manifesté absent.')
        files.append({key:item[key] for key in ('path','role','size','sha256')})
    return {'commit':commit,'profile':manifest['read_surface_format'],
            'surface_digest':manifest['surface_digest'],
            'state_logical_commitment':manifest['state_logical_commitment'],'files':files}


def _member(repository, slug, old, new, before, after):
    _require(old['slug']==slug and new['slug']==slug and old['state_ref']==new['state_ref'],
             'Changement d’identité du membre interdit : '+slug)
    previous,candidate=_endpoint(old,before),_endpoint(new,after)
    a={x['path']:x for x in previous['files']}
    b={x['path']:x for x in candidate['files']}
    added=sorted(set(b)-set(a))
    modified=sorted(x for x in set(a)&set(b) if a[x]!=b[x])
    retired=sorted(set(a)-set(b))
    review=previous['profile']!=candidate['profile'] or bool(retired)
    unchanged=(not added and not modified and not retired
               and previous['surface_digest']==candidate['surface_digest']
               and previous['state_logical_commitment']==candidate['state_logical_commitment']
               and previous['profile']==candidate['profile'])
    return {'format':FORMAT,'repository':repository,'slug':slug,'state_ref':old['state_ref'],
            'previous':previous,'candidate':candidate,
            'changes':{'added':added,'modified':modified,'retired':retired},
            'status':'REVIEW_REQUIRED' if review else 'UNCHANGED' if unchanged else 'CONTINUITY_OK',
            'requires_independent_authorization':review,
            'qualification_established':False,'publication_authorized':False}


def _batch(repository, base_commit, candidate_commit, members):
    review=any(x['status']=='REVIEW_REQUIRED' for x in members)
    status='REVIEW_REQUIRED' if review else 'UNCHANGED' if all(x['status']=='UNCHANGED' for x in members) else 'CONTINUITY_OK'
    report={'format':BATCH,'repository':repository,'base_commit':base_commit,
            'candidate_commit':candidate_commit,'members':members,'status':status,
            'requires_independent_authorization':review,
            'qualification_established':False,'publication_authorized':False}
    return {**report,'digest':_hash(_canonical(report))}


def assert_continuity(report):
    """A report is never approval. Call only on freshly recomputed observations."""
    _require(isinstance(report,dict) and report.get('format')==BATCH and
             report.get('digest')==_hash(_canonical({k:v for k,v in report.items() if k!='digest'})),
             'Rapport de continuité absent ou altéré.')
    _require(report.get('qualification_established') is False and report.get('publication_authorized') is False,
             'Rapport de continuité ne peut pas établir une autorité.')
    members=report.get('members')
    _require(isinstance(members,list) and bool(members),'Rapport de continuité sans membres.')
    issues=[]
    for m in members:
        if (m.get('format')!=FORMAT or m.get('requires_independent_authorization') is not False or
            m.get('status') not in ('UNCHANGED','CONTINUITY_OK') or
            m.get('qualification_established') is not False or m.get('publication_authorized') is not False or
            m['previous']['profile']!=m['candidate']['profile'] or m['changes']['retired']):
            issues.append(m.get('slug','?'))
    _require(not issues and report.get('status') in ('UNCHANGED','CONTINUITY_OK') and
             report.get('requires_independent_authorization') is False,
             'Continuité bloquée (profil modifié ou retrait de fichiers) : '+', '.join(issues)+'. Migration et autorité indépendante distinctes requises; aucune copie ni publication automatique.')
    return report


def inspect_staged_transition(checkout, candidate, *, base_commit, slugs, repository):
    """Observe candidate files against an exact committed base and clean worktree."""
    from .private_collection_sync import _validate_collection, _sha, _files, _json
    checkout=Path(checkout)
    candidate=Path(candidate)
    _require(isinstance(repository,str) and REPO.fullmatch(repository),'Dépôt de continuité invalide.')
    _require(_text(checkout,'rev-parse','HEAD')==base_commit,'HEAD avancé pendant la prévisualisation.')
    rows,trees,index_sha,old,hashes,modes=_selected_committed(checkout,base_commit,slugs)
    _require(_sha(checkout/'kristals/index.json')==index_sha,
             'Index de travail différent des octets commités.')
    idx=_validate_collection(candidate)
    current={row['slug']:row for row in idx['kristals']}
    _require(set(current)==set(slugs),'Sélection exacte du candidat requise.')
    members=[]
    for slug in sorted(slugs):
        work=checkout/'kristals'/slug
        _require(_files(work)==set(hashes[slug]) and
                 all(_sha(work/name)==digest for name,digest in hashes[slug].items()),
                 'Surface de travail différente du commit de base : '+slug)
        new=_json(candidate/'kristals'/slug/'.kristal/sync-manifest.json')
        _require(all(new.get(k)==current[slug].get(k) for k in
                     ('slug','state_ref','state_logical_commitment','surface_digest','file_count')),
                 'Candidat modifié pendant la lecture : '+slug)
        members.append(_member(repository,slug,old[slug],new,base_commit,None))
    _require(_text(checkout,'rev-parse','HEAD')==base_commit,'HEAD avancé pendant la lecture.')
    return _batch(repository,base_commit,None,members)


def inspect_committed_transition(checkout:Path, *, base_commit:str,candidate_commit:str,
                                 slugs:list[str],repository:str):
    """Observe an already-prepared exact local child commit, without Git writes/network."""
    from .private_collection_sync import _private_checkout, _validate_collection, _sha, _files
    checkout=Path(checkout).expanduser().resolve(strict=True)
    _require(isinstance(repository,str) and REPO.fullmatch(repository),'Dépôt de continuité invalide.')
    _require(isinstance(base_commit,str) and OID.fullmatch(base_commit)
             and isinstance(candidate_commit,str) and OID.fullmatch(candidate_commit)
             and base_commit!=candidate_commit,'Deux SHA de commits exacts distincts requis.')
    head,_=_private_checkout(checkout,repository)
    _require(head==candidate_commit,'Le candidat commité ne correspond pas au HEAD local.')
    _require(_text(checkout,'rev-list','--parents','-n','1',candidate_commit).split()==[candidate_commit,base_commit],
             'Le candidat doit être un enfant direct unique de la base observée.')
    a,at,asha,old,ahash,amode=_selected_committed(checkout,base_commit,slugs)
    b,bt,bsha,new,bhash,bmode=_selected_committed(checkout,candidate_commit,slugs)
    _require(set(a)==set(b),'Ajout ou perte de membre de collection interdit.')
    _require(all(a[x]==b[x] and at[x]==bt[x] for x in set(a)-set(slugs)),
             'Modification d’un membre non sélectionné.')
    changed=_git_bytes(checkout,'diff','--name-only','--no-renames','-z',base_commit,candidate_commit,'--')
    try:
        paths=[x.decode('utf-8','strict') for x in changed.split(b'\0') if x]
    except UnicodeError as exc:
        raise ManagerError('Liste de fichiers commités non UTF-8.') from exc
    _require(bool(paths) and all(p=='kristals/index.json' or any(p.startswith('kristals/'+s+'/') for s in slugs) for p in paths),
             'Modification commitée hors périmètre exact.')
    _validate_collection(checkout)
    _require(_sha(checkout/'kristals/index.json')==bsha,'Index de travail différent du candidat commité.')
    for slug in slugs:
        work=checkout/'kristals'/slug
        _require(_files(work)==set(bhash[slug]) and all(_sha(work/name)==digest for name,digest in bhash[slug].items()),
                 'Surface de travail altérée depuis le commit préparé : '+slug)
        _require(all(amode[slug][name]==bmode[slug][name] for name in set(amode[slug])&set(bmode[slug])),
                 'Modification du mode Git d’un fichier de surface interdite.')
    _require(_text(checkout,'rev-parse','HEAD')==candidate_commit,'HEAD avancé pendant la lecture.')
    return _batch(repository,base_commit,candidate_commit,
                  [_member(repository,s,old[s],new[s],base_commit,candidate_commit) for s in sorted(slugs)])
