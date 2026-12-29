"""Candidate private GitHub publication transport gate.

Owner adoption and independently issued qualification/authorization are external.
No issuer, trust bootstrap, key creation, activation, or public C1/C2 reuse.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

REQUEST_FORMAT = 'kristal.private-publication-request/0.1-candidate'
TRUST_FORMAT = 'kristal.private-publication-trust/0.1-candidate'
QUAL_FORMAT = 'kristal.private-publication-qualification/0.1-candidate'
AUTH_FORMAT = 'kristal.private-publication-authorization/0.1-candidate'
REV_FORMAT = 'kristal.private-publication-revocations/0.1-candidate'
HEX = re.compile(r'^[a-f0-9]{40}$')
SHA = re.compile(r'^sha256:[a-f0-9]{64}$')
REPO = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')
ID = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')


class PrivateGateError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise PrivateGateError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return 'sha256:' + hashlib.sha256(canonical(value)).hexdigest()


def exact_fields(value, fields):
    need(isinstance(value, dict) and set(value) == set(fields), 'Private policy fields invalid or incomplete')


def request_for_commit(fed, clones, record):
    """Re-derive exact request from actual local Git objects, never session assertions alone."""
    from .publication_continuity import inspect_committed_transition, assert_continuity
    repo = record.get('repo')
    parent, commit = record.get('parent'), record.get('commit')
    slugs = record.get('slugs')
    need(repo in fed.REPOS and isinstance(parent,str) and HEX.fullmatch(parent)
         and isinstance(commit,str) and HEX.fullmatch(commit) and isinstance(slugs,list)
         and slugs and all(isinstance(s,str) and SLUG.fullmatch(s) for s in slugs)
         and len(set(slugs)) == len(slugs), 'Invalid prepared commit identity')
    checkout, head = fed._checkout(fed._safe(Path(clones)), repo)
    need(head == commit, 'Prepared exact commit is no longer HEAD')
    repository = fed.OWNER + '/' + repo
    report = inspect_committed_transition(checkout, base_commit=parent, candidate_commit=commit,
                                          slugs=sorted(slugs), repository=repository)
    assert_continuity(report)
    continuity_digest = report.get('digest')
    need(isinstance(continuity_digest,str) and SHA.fullmatch(continuity_digest), 'Missing continuity digest')
    request = {'format':REQUEST_FORMAT,'repository':repository,'base_commit':parent,
               'candidate_commit':commit,'slugs':sorted(slugs),'continuity_digest':continuity_digest,
               'operation':'PRIVATE_GITHUB_PUSH'}
    return {'request':request,'request_digest':digest(request),'continuity':report,
            'qualification_established':False,'publication_authorized':False}


def _utc(value):
    need(isinstance(value,str) and value.endswith('Z'),'Explicit UTC timestamp required')
    try: return dt.datetime.fromisoformat(value[:-1]+'+00:00')
    except ValueError as exc: raise PrivateGateError('Invalid UTC timestamp') from exc


def _window(payload, now):
    issued, expires = _utc(payload['issued_at']), _utc(payload['expires_at'])
    need(issued <= now < expires, 'Private policy evidence expired or not yet valid')


def _key(value):
    need(isinstance(value,str),'Invalid trusted key')
    try:
        raw=base64.b64decode(value,validate=True)
    except Exception as exc: raise PrivateGateError('Trusted key is not canonical base64') from exc
    need(len(raw)==32 and base64.b64encode(raw).decode('ascii')==value,'Trusted key is not canonical Ed25519')
    return raw


def _signed(envelope, public_key):
    exact_fields(envelope, {'payload','signature'})
    need(isinstance(envelope['payload'],dict) and isinstance(envelope['signature'],str),'Invalid signed envelope')
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            base64.b64decode(envelope['signature'],validate=True), canonical(envelope['payload']))
    except ImportError as exc:
        raise PrivateGateError('Independent signature verification requires cryptography>=42') from exc
    except Exception as exc:
        raise PrivateGateError('Private publication signature invalid') from exc
    return envelope['payload']


def _no_duplicates(pairs):
    result={}
    for k,v in pairs:
        need(k not in result,'Duplicate JSON key in private policy')
        result[k]=v
    return result


def _safe_bytes(fed, home, relative, limit):
    p=fed._safe(home / relative)
    need(p.is_relative_to(home) and p.is_file() and p.stat().st_size<=limit, 'Missing or invalid local private policy evidence: '+str(relative))
    return p.read_bytes()


def _read(fed, home, relative):
    try:
        result=json.loads(_safe_bytes(fed,home,relative,4*1024*1024).decode('utf-8'),object_pairs_hook=_no_duplicates)
    except (ValueError,UnicodeError,OSError) as exc:
        raise PrivateGateError('Missing or malformed private policy evidence: '+str(relative)) from exc
    need(isinstance(result,dict),'Policy evidence must be a JSON object')
    return result


def verify_request(fed, clones, record, *, policy_dir=None, trust_pin=None, protected_roots=()):
    """Verify owner-enrolled independent receipts for the re-derived exact commit.
    This verifier does not grant authority; it enforces a candidate policy adopted
    outside the source/clone/Updater session. Never accepts a typed reference.
    """
    observed=request_for_commit(fed,clones,record)
    req=observed['request']; req_digest=observed['request_digest']
    raw_dir=policy_dir or os.environ.get('KRISTAL_PRIVATE_POLICY_DIR','')
    expected_pin=trust_pin or os.environ.get('KRISTAL_PRIVATE_TRUST_PIN','')
    need(bool(raw_dir) and isinstance(expected_pin,str) and SHA.fullmatch(expected_pin),
         'Private trust is not enrolled: configure independent policy directory and its trusted pin.')
    home=fed._safe(Path(raw_dir)); fed._outside_git(home)
    clone_root=fed._safe(Path(clones))
    need(home.is_dir() and not home.is_relative_to(clone_root) and not clone_root.is_relative_to(home),
         'Private trust store must be independent of clones')
    for root in protected_roots:
        other=fed._safe(Path(root))
        need(not home.is_relative_to(other) and not other.is_relative_to(home), 'Private trust store overlaps protected source or session roots')
    trust=_read(fed,home,'trust.json')
    exact_fields(trust,{'format','policy_id','qualifier_public_key','approver_public_key','allowed_repositories'})
    need(trust['format']==TRUST_FORMAT and digest(trust)==expected_pin,'Private trust anchor absent or changed')
    need(isinstance(trust['policy_id'],str) and ID.fullmatch(trust['policy_id']),'Invalid policy identity')
    qkey, akey = _key(trust['qualifier_public_key']), _key(trust['approver_public_key'])
    need(qkey!=akey,'Independent qualification and approval require different enrolled keys')
    allowed=trust['allowed_repositories']
    need(isinstance(allowed,list) and all(isinstance(r,str) and REPO.fullmatch(r) for r in allowed)
         and len(set(allowed))==len(allowed) and req['repository'] in allowed,'Repository not enrolled')
    now=dt.datetime.now(dt.timezone.utc)
    revoked=_signed(_read(fed,home,'revocations.json'),akey)
    exact_fields(revoked,{'format','policy_id','revoked_receipt_ids','issued_at','expires_at'})
    need(revoked['format']==REV_FORMAT and revoked['policy_id']==trust['policy_id'],'Wrong revocation policy')
    _window(revoked,now)
    ids=revoked['revoked_receipt_ids']
    need(isinstance(ids,list) and all(isinstance(i,str) and ID.fullmatch(i) for i in ids),'Invalid revocations')
    commit=req['candidate_commit']
    qualification_envelope=_read(fed,home,'qualifications/'+commit+'.json')
    qualification=_signed(qualification_envelope,qkey)
    exact_fields(qualification,{'format','policy_id','receipt_id','request_digest','result','evidence_digest','issued_at','expires_at'})
    need(qualification['format']==QUAL_FORMAT and qualification['policy_id']==trust['policy_id']
         and qualification['request_digest']==req_digest and qualification['result']=='PASS','Qualification is not PASS for this exact request')
    _window(qualification,now)
    evidence_digest=qualification['evidence_digest']
    need(isinstance(evidence_digest,str) and SHA.fullmatch(evidence_digest),'Invalid independent evidence digest')
    evidence=_safe_bytes(fed,home,'evidence/'+evidence_digest.removeprefix('sha256:')+'.json',64*1024*1024)
    need('sha256:'+hashlib.sha256(evidence).hexdigest()==evidence_digest,'Independent evidence bytes differ')
    authorization=_signed(_read(fed,home,'authorizations/'+commit+'.json'),akey)
    exact_fields(authorization,{'format','policy_id','receipt_id','request_digest','qualification_receipt_digest','decision','issued_at','expires_at'})
    need(authorization['format']==AUTH_FORMAT and authorization['policy_id']==trust['policy_id']
         and authorization['request_digest']==req_digest and authorization['decision']=='AUTHORIZE'
         and authorization['qualification_receipt_digest']==digest(qualification_envelope),
         'Authorization is not bound to the exact signed qualification and request')
    _window(authorization,now)
    rid=[qualification['receipt_id'],authorization['receipt_id']]
    need(all(isinstance(i,str) and ID.fullmatch(i) and i not in ids for i in rid) and rid[0]!=rid[1], 'Invalid/revoked private receipt')
    return {'status':'PRIVATE_POLICY_RECEIPTS_VERIFIED','repository':req['repository'],'candidate_commit':commit,
            'request_digest':req_digest,'continuity_digest':req['continuity_digest'],'policy_id':trust['policy_id'],
            'qualification_receipt_id':rid[0],'authorization_receipt_id':rid[1],'qualification_evidence_digest':evidence_digest,
            'trust_pin':expected_pin,'qualification_expires_at':qualification['expires_at'],
            'authorization_expires_at':authorization['expires_at'],
            'note':'Signer authority and revocation freshness depend on owner-enrolled external trust; no new qualification issued here.'}
