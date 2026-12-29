"""Manager-owned observed federation snapshots; supports historic v1 and individual v2 routes.

The immutable migration anchor is not this changing catalog. Current snapshots
never establish qualification, grant publication, or change visibility.
"""
from __future__ import annotations
import argparse, json, re, sys, time
from pathlib import Path
from . import github_federation as git

FORMAT = 'koa.manager.current-federation/1'
FORMAT_V2 = 'koa.manager.current-federation/2'
SHA = re.compile(r'^sha256:[0-9a-f]{64}$')
SLUG = re.compile(r'^[a-z0-9][a-z0-9-]*$')


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(doc):
    return git._hash(git._canonical({k:v for k,v in doc.items() if k!='registry_digest'}))


def validate(doc):
    need(doc.get('format') in (FORMAT,FORMAT_V2) and doc.get('owner') == git.OWNER
         and doc.get('publication_authorized') is False
         and doc.get('qualification') == 'NOT_EVALUATED','Not an observed current registry')
    need(doc.get('registry_digest') == digest(doc),'Current registry digest mismatch')
    need(type(doc.get('remote_checked')) is bool,'Invalid remote check flag')
    repos=doc['repositories']
    if doc['format']==FORMAT:
        size=git.REPOS
        source_rows=None
    else:
        source_rows,_=git.source()
        size={'kristal-'+slug:1 for slug in source_rows}
        need(isinstance(doc.get('parent_registry_digest'),str)
             and SHA.fullmatch(doc['parent_registry_digest']),'Migration lineage digest invalid')
    need(set(repos)==set(size),'Unexpected host scope')
    seen=set()
    for name,r in repos.items():
        need(r['repository']==git.OWNER+'/'+name and git.OID.fullmatch(r['commit'])
             and SHA.fullmatch(r['index_digest']),'Invalid host record: '+name)
        members=r['members']
        need(len(members)==size[name] and not seen.intersection(members),'Invalid member scope: '+name)
        for slug,m in members.items():
            need(SLUG.fullmatch(slug) and isinstance(m['state_ref'],str) and m['state_ref']
                 and SHA.fullmatch(m['surface_digest']) and git.OID.fullmatch(m['tree']),'Invalid member: '+slug)
            if source_rows is not None:
                need(slug in source_rows and source_rows[slug]['state_ref']==m['state_ref'],'State identity drift: '+slug)
        if name.startswith('kristal-'):
            need(set(members)=={name[8:]},'Wrong standalone member')
        if source_rows is not None:
            need(set(r)<={'repository','commit','index_digest','members','visibility','categories'}
                 and r.get('visibility') in ('private','public'),'Invalid v2 host visibility or properties')
            if 'categories' in r:
                categories=r['categories']
                need(isinstance(categories,list) and all(isinstance(c,str) and SLUG.fullmatch(c) for c in categories)
                     and categories==sorted(set(categories)),'Invalid v2 categories')
        seen.update(members)
    need(len(seen)==127,'Expected 127 members')
    return doc


def load(path):
    path=git._safe(path)
    git._outside_git(path)
    return validate(git._read(path))


def routes(doc, slugs):
    validate(doc)
    table={slug:h['repository'] for h in doc['repositories'].values() for slug in h['members']}
    need(all(x in table for x in slugs),'Unknown Kristal')
    return {x:table[x] for x in slugs}


def observe(clones, expected, *, remote=False):
    clones=git._safe(clones)
    git._outside_git(clones)
    need(clones.is_dir(),'Federation clone root missing')
    out={}
    for i,name in enumerate(sorted(expected),1):
        print(f'Federation {i}/{len(expected)}: {name}',file=sys.stderr,flush=True)
        p,head=git._checkout(clones,name)
        rows,trees=git._committed(p,head)
        ref=expected[name]['members']
        need(set(rows)==set(ref),'Membership drift: '+name)
        need(all(rows[s]['state_ref']==ref[s]['state_ref'] for s in rows),'State identity drift: '+name)
        idx=json.loads(git._git(p,'show',head+':kristals/index.json'))
        visibility=expected[name].get('visibility','private')
        if remote:
            if visibility=='private':
                git._private_remote(name)
            else:
                git._remote(name,visibility)
            need(git._remote_head(name)==head,'Remote HEAD differs: '+name)
        item={'repository':git.OWNER+'/'+name,'commit':head,'index_digest':idx['index_digest'],
              'members':{s:{'tree':trees[s],'state_ref':rows[s]['state_ref'],
                           'surface_digest':rows[s]['surface_digest']} for s in sorted(rows)}}
        if 'visibility' in expected[name]:
            item['visibility']=visibility
            if 'categories' in expected[name]:
                item['categories']=expected[name]['categories']
        out[name]=item
        if remote and i<len(expected):
            time.sleep(2)
    for name,r in out.items():
        _,head=git._checkout(clones,name)
        need(head==r['commit'],'HEAD advanced during capture: '+name)
    return out


def capture(clones, out, *, seed=None, previous=None, remote=False):
    need(bool(seed)!=bool(previous),'Provide exactly one migration seed or previous current registry')
    clones=git._safe(clones)
    out=git._safe(out)
    git._outside_git(out)
    need(not out.exists() and not out.is_relative_to(clones) and not clones.is_relative_to(out),
         'New disjoint registry required')
    prior=git.load_registry(seed) if seed else load(previous)
    fmt=(FORMAT_V2 if prior['format'] in (git.FORMAT_V2,FORMAT_V2) else FORMAT)
    repos=observe(clones,prior['repositories'],remote=remote)
    doc={'format':fmt,'owner':git.OWNER,'created_at':git.now(),'publication_authorized':False,
         'qualification':'NOT_EVALUATED','remote_checked':remote,
         'parent_registry_digest':prior['registry_digest'],'repositories':repos}
    doc['registry_digest']=digest(doc)
    validate(doc)
    git._write_new(out,doc)
    return doc


def verify(clones, registry):
    doc=load(registry)
    observed=observe(clones,doc['repositories'])
    need(observed==doc['repositories'],'Committed federation changed; capture a new registry explicitly')
    return doc


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sp=p.add_subparsers(dest='action',required=True)
    a=sp.add_parser('capture')
    a.add_argument('--clones',type=Path,default=git.default_clones())
    a.add_argument('--out',type=Path,required=True)
    g=a.add_mutually_exclusive_group(required=True)
    g.add_argument('--seed',type=Path)
    g.add_argument('--previous',type=Path)
    a.add_argument('--verify-remote',action='store_true')
    a=sp.add_parser('verify')
    a.add_argument('--clones',type=Path,default=git.default_clones())
    a.add_argument('--registry',type=Path,required=True)
    a=sp.add_parser('route')
    a.add_argument('--registry',type=Path,required=True)
    a.add_argument('slug',nargs='+')
    a=p.parse_args()
    try:
        if a.action=='route':
            print(json.dumps(routes(load(a.registry),a.slug),indent=2))
            return 0
        d=capture(a.clones,a.out,seed=a.seed,previous=a.previous,remote=a.verify_remote) if a.action=='capture' else verify(a.clones,a.registry)
        print(json.dumps({'status':'CURRENT_FEDERATION_VERIFIED','registry_digest':d['registry_digest'],
                          'repositories':len(d['repositories']),
                          'kristals':sum(len(x['members']) for x in d['repositories'].values()),
                          'remote_checked_at_capture':d['remote_checked'],'publication_authorized':False},indent=2))
        return 0
    except Exception as e:
        print('STOP: '+str(e),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
