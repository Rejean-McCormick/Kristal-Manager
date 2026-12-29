"""Local candidate-only observation of an already-reviewed visibility change.

No GitHub visibility edit, clone modification, active-registry modification,
publication, or qualification. External owner review and public authorization
must precede actual exposure.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

from . import github_federation as fed
from .publication_continuity import _selected_committed
from .private_collection_sync import _validate_collection

FORMAT='koa.manager.github-visibility-observation/1.0'
POINTER='koa.manager.github-federation-active/1.0'


def need(ok,msg):
    if not ok:raise ValueError(msg)


def digest(doc,key):
    return fed._hash(fed._canonical({k:v for k,v in doc.items() if k!=key}))


def active():
    registry=fed.default_registry()
    need(registry.name=='registry-v2.json','Registre v2 actif requis.')
    doc=fed.load_registry(registry)
    marker=fed._safe(registry.parent/'active-registry.json')
    expected={'format':POINTER,'registry':str(registry),'registry_digest':doc['registry_digest']}
    need(fed._read(marker)==expected,'Pointeur actif différent du registre.')
    return registry,marker,doc


def _host(checkout,head,full,visibility):
    # Require the separate, reviewed host-visibility work to have produced
    # the actual committed V10 binding. Do not invent or modify a binding.
    paths=('.kristal/node.json','.kristal/bindings/github.json','.kristal/capabilities.json')
    docs=[]
    for rel in paths:
        val=json.loads(fed._git(checkout,'show',head+':'+rel))
        need(isinstance(val,dict) and fed._read(checkout/rel)==val,'Métadonnées hôtes locales/commitées différentes.')
        docs.append(val)
    node,binding,caps=docs
    need(node.get('schema_version')=='10.0' and node.get('artifact_type')=='kristal_node_manifest'
         and 'collection' in node.get('roles',[]),'Identité V10 invalide.')
    need(caps.get('schema_version')=='10.0' and caps.get('artifact_type')=='kristal_v10_capabilities',
         'Capacités V10 absentes.')
    need(binding.get('schema_version')=='10.0' and binding.get('artifact_type')=='kristal_host_binding'
         and binding.get('node_id')==node.get('node_id')
         and binding.get('profile',{}).get('id')=='kristal.host/github','Binding V10 invalide.')
    resource=binding.get('resource',{})
    need(resource.get('visibility')==visibility and resource.get('kind')=='repository'
         and str(resource.get('locator','')).casefold()==('github://'+full).casefold(),
         'Le binding commité ne correspond pas à la visibilité GitHub observée.')
    need(any(isinstance(x,dict) and x.get('binding_id')==binding.get('binding_id')
             and x.get('descriptor')==paths[1] for x in node.get('bindings',[])),
         'Le nœud ne référence pas le binding GitHub.')
    return fed._hash(fed._canonical(binding))


def build(clones,repository):
    registry,marker,doc=active()
    need(repository in doc['repositories'],'Dépôt hors du registre v2 actif.')
    old=fed.registry_visibility(doc,repository)
    repo=fed.OWNER+'/'+repository
    login=json.loads(fed._run(['gh','api','--method','GET','user','--hostname','github.com'])).get('login')
    need(isinstance(login,str) and login.casefold()==fed.OWNER.casefold(),'Compte GitHub du propriétaire requis.')
    meta=json.loads(fed._run(['gh','api','--method','GET','repos/'+repo,'--hostname','github.com']))
    value=meta.get('visibility')
    need(value in ('private','public') and value!=old,'Aucun changement de visibilité privé/public à observer.')
    fed._remote(repository,value)
    checkout,head=fed._checkout(fed._safe(clones),repository)
    need(fed._remote_head(repository)==head,'HEAD local différent du serveur; aucun réglage modifié.')
    need(not fed._git(checkout,'status','--porcelain=v1','--untracked-files=all'),'Clone modifié.')
    rows,trees=fed._committed(checkout,head)
    registered=doc['repositories'][repository]['members']
    need(set(rows)==set(registered) and len(rows)==1
         and all(rows[s]['state_ref']==registered[s]['state_ref'] for s in rows),'Routage ou identité modifié.')
    slug=next(iter(rows))
    _selected_committed(checkout,head,[slug])
    local=_validate_collection(checkout)
    need(local['kristals']==[rows[slug]],'Surface de travail différente de la projection Git.')
    if value=='public':
        need(rows[slug]['entrypoint']=='kristals/'+slug+'/AI_START_HERE.md',
             'Profil privé limité : observation publique refusée; parcours public séparé requis.')
    binding_digest=_host(checkout,head,repo,value)
    need(fed._checkout(fed._safe(clones),repository)[1]==head
         and fed._remote_head(repository)==head,'HEAD avancé pendant observation.')
    fed._remote(repository,value)
    need(active()[2]==doc,'Registre actif changé pendant observation.')
    candidate=deepcopy(doc)
    candidate['repositories'][repository]['visibility']=value
    candidate['registry_digest']=digest(candidate,'registry_digest')
    fed._validate_registry(candidate)
    plan={'format':FORMAT,'registry':str(registry),'old_registry_digest':doc['registry_digest'],
          'repository':repository,'old_visibility':old,'observed_visibility':value,
          'observed_commit':head,'observed_tree':trees[slug],'observed_surface_digest':rows[slug]['surface_digest'],
          'binding_digest':binding_digest,'clones':str(fed._safe(clones)),
          'candidate_registry':candidate,'qualification_established':False,
          'publication_authorized':False,'github_visibility_changed':False,
          'active_registry_modified':False}
    return {**plan,'plan_digest':digest(plan,'plan_digest')}


def plan(clones,repository,out):
    out=fed._safe(out)
    fed._outside_git(out)
    need(not out.is_relative_to(fed._safe(clones)),'Plan local privé hors des clones requis.')
    need(not out.exists(),'Nouveau fichier d’observation obligatoire.')
    p=build(clones,repository)
    fed._write_new(out,p)
    return p


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--clones',type=Path,default=fed.default_clones())
    ap.add_argument('--repository',required=True)
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args(argv)
    try:
        p=plan(args.clones,args.repository,args.out)
        print(json.dumps({k:v for k,v in p.items() if k!='candidate_registry'},ensure_ascii=False,indent=2))
        return 0
    except Exception as exc:
        print('ARRÊT visibilité :',exc,file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
