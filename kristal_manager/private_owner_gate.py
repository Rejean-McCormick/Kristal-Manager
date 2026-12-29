"""Owner-approved transport of an exact commit to an already-private GitHub repo.

Not a C1/C2/C3 qualification, signature, public authorization, or visibility
transition. The local operator explicitly confirms the exact request digest.
GitHub independently identifies the authenticated operator as account owner
and confirms private ACL and push permission. Public repositories fail closed.
This verifier does not push, enroll a key, or change settings.
"""
from __future__ import annotations
from pathlib import Path
import json
import re

from .core import ManagerError
from .publication_continuity import inspect_committed_transition, assert_continuity
from .publication_stage import _canonical, _hash

REQUEST_FORMAT = 'kristal.private-owner-publication-request/1.0'
DECISION = 'AUTHORIZE_PRIVATE_PUSH'
STATUS = 'PRIVATE_OWNER_CONFIRMATION_VERIFIED'
HEX = re.compile(r'^[a-f0-9]{40}$')
SHA = re.compile(r'^sha256:[0-9a-f]{64}$')
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')


class PrivateOwnerGateError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise PrivateOwnerGateError(message)


def _registry(fed, clones, registry, protected_roots=()):
    path = fed._safe(Path(registry))
    clones = fed._safe(Path(clones))
    fed._outside_git(path)
    need(not path.is_relative_to(clones), 'Registre privé hors du dossier des clones requis.')
    for raw in protected_roots:
        root = fed._safe(Path(raw))
        need(not path.is_relative_to(root), 'Registre privé hors des sources et des sessions requis.')
    return fed.load_registry(path)


def _live_private_owner(fed, repository, parent):
    # Authenticate the actual GitHub account, not a freely typed identity.
    login = json.loads(fed._run(['gh','api','--method','GET','user','--hostname','github.com'])).get('login')
    need(isinstance(login,str) and login.casefold() == fed.OWNER.casefold(),
         'Le compte GitHub authentifié ne correspond pas au propriétaire attendu.')
    remote = fed._private_remote(repository)
    need(isinstance(remote,dict) and remote.get('private') is True
         and remote.get('visibility') == 'private'
         and str(remote.get('full_name','')).casefold() == (fed.OWNER+'/'+repository).casefold()
         and remote.get('default_branch') == 'main'
         and isinstance(remote.get('permissions'),dict)
         and remote['permissions'].get('push') is True,
         'GitHub ne confirme pas le dépôt privé exact et la permission de pousser.')
    need(fed._remote_head(repository) == parent,
         'La branche main distante a avancé : aucune publication.')
    return login


def request_for_commit(fed, clones, record, registry, *, protected_roots=()):
    """Recompute exact request from validated registration and committed Git bytes."""
    need(isinstance(record,dict) and record.get('status') == 'LOCAL_COMMIT_PREPARED',
         'Commit local préparé requis.')
    repo = record.get('repo')
    parent, commit, slugs = record.get('parent'), record.get('commit'), record.get('slugs')
    need(isinstance(repo,str) and SLUG.fullmatch(repo)
         and isinstance(parent,str) and HEX.fullmatch(parent)
         and isinstance(commit,str) and HEX.fullmatch(commit) and parent != commit
         and isinstance(slugs,list) and slugs and all(isinstance(s,str) and SLUG.fullmatch(s) for s in slugs)
         and len(set(slugs)) == len(slugs), 'Identité de commit préparé invalide.')
    data = _registry(fed, clones, registry, protected_roots)
    need(repo in data['repositories'] and fed.registry_visibility(data,repo) == 'private',
         'Dépôt public ou hors registre : parcours privé interdit.')
    try:
        fed.require_private_route(data,repo)
    except ManagerError as exc:
        raise PrivateOwnerGateError(str(exc)) from exc
    members = data['repositories'][repo]['members']
    need(set(slugs) <= set(members), 'Périmètre du commit hors des Kristals enregistrés.')
    checkout, head = fed._checkout(fed._safe(Path(clones)),repo)
    need(head == commit and isinstance(record.get('path'),str)
         and fed._safe(Path(record['path'])) == checkout,
         'Clone et SHA exact du commit préparé différents.')
    base_rows, _ = fed._committed(checkout,parent)
    candidate_rows, _ = fed._committed(checkout,commit)
    for rows in (base_rows,candidate_rows):
        need(set(rows) == set(members) and all(rows[s]['state_ref']==members[s]['state_ref'] for s in rows),
             'Identités ou périmètre du dépôt différents du registre.')
    full = fed.OWNER+'/'+repo
    report = inspect_committed_transition(checkout,base_commit=parent,candidate_commit=commit,
                                          slugs=sorted(slugs),repository=full)
    assert_continuity(report)
    continuity_digest = report.get('digest')
    need(isinstance(continuity_digest,str) and SHA.fullmatch(continuity_digest),
         'Empreinte de continuité absente.')
    login = _live_private_owner(fed,repo,parent)
    need(fed._checkout(fed._safe(Path(clones)),repo)[1] == commit
         and not fed._git(checkout,'status','--porcelain=v1','--untracked-files=all'),
         'HEAD ou clone modifié pendant le contrôle.')
    req = {'format':REQUEST_FORMAT,'repository':full,'base_commit':parent,'candidate_commit':commit,
           'slugs':sorted(slugs),'continuity_digest':continuity_digest,
           'registry_digest':data['registry_digest'],'operation':'PRIVATE_GITHUB_PUSH',
           'visibility':'private','github_owner':login.casefold()}
    return {'request':req,'request_digest':_hash(_canonical(req)),'continuity':report,
            'qualification_established':False,'publication_authorized':False}


def verify_request(fed, clones, record, registry, *, owner_confirmation, protected_roots=()):
    """Revalidate immediately before push; confirmation is local, not signed evidence."""
    need(isinstance(owner_confirmation,dict)
         and set(owner_confirmation) == {'decision','request_digest'}
         and owner_confirmation.get('decision') == DECISION
         and isinstance(owner_confirmation.get('request_digest'),str)
         and SHA.fullmatch(owner_confirmation['request_digest']),
         'Confirmation locale explicite du propriétaire absente.')
    checked = request_for_commit(fed,clones,record,registry,protected_roots=protected_roots)
    need(checked['request_digest'] == owner_confirmation['request_digest'],
         'Demande exacte modifiée après confirmation : revoir avant toute publication.')
    req=checked['request']
    return {'status':STATUS,'request_digest':checked['request_digest'],
            'repository':req['repository'],'candidate_commit':req['candidate_commit'],
            'continuity_digest':req['continuity_digest'],'github_owner':req['github_owner'],
            'qualification_established':False,'independent_qualification_verified':False,
            'owner_confirmation_mode':'LOCAL_EXPLICIT_REQUEST_DIGEST',
            'note':'Autorisation locale limitée au transport privé; pas de qualification ni publication publique.'}
