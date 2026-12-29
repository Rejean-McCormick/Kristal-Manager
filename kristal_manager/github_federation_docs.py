"""Versioned local documentation projections of the verified Manager registry.

No Git staging, commit, push, qualification, hub registration or authoring edits.
Prepare candidates before Bootstrap adoption; apply only after the exact host
metadata addition is committed locally. Preserve all owner text outside a
clearly marked, Manager-owned documentation block.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import os
import tempfile
from datetime import datetime, timezone

from . import github_federation as fed
from .core import ManagerError
from .private_collection_sync import _private_checkout
from .publication_stage import _hash, _canonical

BEGIN = '<!-- kristal-manager-federation-docs:begin -->'
END = '<!-- kristal-manager-federation-docs:end -->'
FORMAT = 'koa.manager.github-federation-doc-plan/1.0'
PATHS = ('README.md','AGENTS.md','docs/FEDERATED_HOST.md','docs/ai/INDEX.md','docs/ai/AI_CONTEXT.md')
HOST_FILES = {'.kristal/node.json','.kristal/bindings/github.json',
              '.kristal/capabilities.json','.kristal/bootstrap-state.json'}


def fail(msg):
    raise ManagerError(msg)


def token(value):
    return _hash(_canonical(value))


def _read_optional(path):
    p=fed._safe(path)
    if not p.exists(): return None
    if not p.is_file() or p.stat().st_size>2*1024*1024:
        fail('Document inattendu : '+str(p))
    return p.read_bytes()


def merge_block(old, body):
    # Keep exact owner bytes, including BOM, newline style and text outside the
    # managed block. Refuse malformed/duplicated markers instead of repairing.
    text=(old or b'').decode('utf-8')
    newline='\r\n' if '\r\n' in text else '\n'
    bcount,ecount=text.count(BEGIN),text.count(END)
    block=(BEGIN+'\n'+body.strip()+'\n'+END+'\n').replace('\n',newline)
    if bcount!=ecount or bcount>1:
        fail('Marqueurs documentaires ambigus ; revue manuelle requise')
    if bcount==1:
        a=text.index(BEGIN); b=text.index(END)
        if b<a: fail('Marqueurs documentaires inversés')
        b+=len(END)
        if text[b:b+len(newline)]==newline: b+=len(newline)
        return (text[:a]+block+text[b:]).encode('utf8')
    sep='' if not text or text.endswith(newline*2) else (newline if text.endswith(newline) else newline*2)
    return (text+sep+block).encode('utf8')


def md(value):
    # Prevent table syntax or external hyperlinks from injected titles.
    return str(value).replace('\n',' ').replace('\r',' ').replace('|','\\|').replace('<','&lt;').replace('>','&gt;').replace('[','\\[').replace(']','\\]')


def blocks(name,rows):
    kind='Dépôt autonome (collection technique à un seul Kristal)' if name.startswith('kristal-') else 'Collection thématique'
    members=[]
    for slug,row in sorted(rows.items()):
        entry=row.get('entrypoint')
        if entry not in (f'kristals/{slug}/AI_START_HERE.md',f'kristals/{slug}/README.md'):
            fail('Entrée de lecture inattendue : '+slug)
        members.append(f"| `{slug}` | {md(row.get('title') or slug)} | [Lire](../{entry}) |")
    table='\n'.join(['| Kristal | Titre | Surface |','|---|---|---|',*members])
    return {
        'README.md':f"""## Hébergement fédéré — documentation dérivée de Manager

{kind}. {len(rows)} Kristal(s) répertorié(s) dans l'index de ce dépôt.
Consulter [les membres et les responsabilités](docs/FEDERATED_HOST.md)
et [la navigation IA](docs/ai/INDEX.md).

Ce dépôt privé héberge des surfaces de lecture dérivées. Les sources
canoniques, versions sémantiques, qualifications et autorisations restent
chez leurs propriétaires. L'index local ne confère aucun droit de publication.
""",
        'AGENTS.md':"""## Fédération GitHub — garde-fous opérationnels

Commencer par [docs/ai/INDEX.md](docs/ai/INDEX.md), puis consulter le
[contexte IA](docs/ai/AI_CONTEXT.md) et [l'index des membres](kristals/index.json).
Ne pas modifier le canon, les identités state_ref, les manifestes Bootstrap ou
les fichiers de lecture pour obtenir un PASS. Manager route les surfaces
prêtes du Kit; Bootstrap possède l'identité hôte; C1/C2/C3 restent distincts.
Aucun push, changement de visibilité, publication ou activation n'est implicite.
Ces consignes générées s'ajoutent aux règles propriétaires existantes.
""",
        'docs/FEDERATED_HOST.md':f"""# Hébergement de {name}

**Type :** {kind}. **Périmètre :** {len(rows)} membre(s), selon l'index commité
contrôlé par le registre local de Kristal-Manager.

{table}

## Autorités et contrôles

- Le canon et les state_ref appartiennent aux Kristals; l'index est dérivé.
- Manager : inventaire, routage, préparation et transfert local gardé.
- Bootstrap : identité hôte, liaison GitHub et ledger des fichiers gérés.
- Framework : contrats; Kit : surfaces; autorités C1/C2/C3 : preuves et droits.
- Le node_id hôte n'est ni un state_ref ni une permission de publication.
- Consulter [index.json](../kristals/index.json) au commit exact utilisé.
- Ne pas conclure qu'une surface est qualifiée ou qu'une ACL est encore privée
  à partir de cette doc. Vérifier les métadonnées hôtes et GitHub au moment
  de l'action. Les documents de ce dépôt sont réservés à son périmètre privé.

La documentation est une vue reconstruite, sans nouveau registre d'autorité.
""",
        'docs/ai/INDEX.md':"""# Navigation IA — hôte Kristal

1. [README](../../README.md) : portée de l'hôte.
2. [Consignes agents](../../AGENTS.md) : frontières et autorisations.
3. [Hôte et liste des membres](../FEDERATED_HOST.md).
4. [Index commité](../../kristals/index.json).
5. [Contexte IA](AI_CONTEXT.md).

Pour lire un Kristal, suivre son entrypoint exact dans l'index. Ne pas
supposer une capacité sémantique ou un accès à d'autres dépôts.
""",
        'docs/ai/AI_CONTEXT.md':"""# Contexte IA — surface de lecture fédérée

Identifier le dépôt, le commit exact, le slug, le state_ref et les droits
avant toute lecture, analyse ou transfert. L'index de collection est une
projection opérationnelle, pas le registre canonique, ni un reçu C1/C2/C3.
Les copies de migration ne retirent pas ni ne remplacent une éventuelle
surface historique. Ne pas joindre le registre privé ou les documents
d'autres hôtes à une publication publique. Préserver les fichiers existants.
"""
    }


def host_ready(p,head,baseline,name,*,individual=False):
    # v2 baselines already integrate Bootstrap-managed host files from the
    # migration root commit. v1 continues to require the old adoption lineage.
    if individual:
        if head!=baseline:
            fed._git(p,'merge-base','--is-ancestor',baseline,head)
    else:
        if head==baseline:
            if (p/'.kristal').exists():
                fail('Fichiers hôtes non commités ou inattendus : '+name)
            return False
        chain=fed._git(p,'rev-list','--first-parent','--reverse',baseline+'..'+head).splitlines()
        if not chain or fed._git(p,'rev-list','--parents','-n','1',chain[0]).split()!=[chain[0],baseline]:
            fail('Lignée de migration inattendue : '+name)
        changes=fed._git(p,'diff-tree','--no-commit-id','--name-status','-r','--no-renames',baseline,chain[0]).splitlines()
        if set(changes)!={'A\t'+f for f in HOST_FILES} or len(changes)!=4:
            fail('Premier commit d’adoption Bootstrap attendu avant toute documentation : '+name)
    _private_checkout(p,expected_repository=fed.OWNER+'/'+name)
    ledger=fed._read(p/'.kristal/bootstrap-state.json')
    if ledger.get('artifact_type')!='kristal_bootstrap_state' or set(ledger.get('managed_files',{}))!=HOST_FILES-{'.kristal/bootstrap-state.json'}:
        fail('Ledger Bootstrap inattendu : '+name)
    # Source bytes can be CRLF in checkout; Bootstrap hashes UTF-8 LF text.
    import hashlib
    for rel,expected in ledger['managed_files'].items():
        f=fed._safe(p/rel)
        if hashlib.sha256(f.read_text(encoding='utf8').encode()).hexdigest()!=expected:
            fail('Ledger Bootstrap divergent : '+name)
    if ledger.get('node_id')!=fed._read(p/'.kristal/node.json').get('node_id'):
        fail('Ledger et node_id divergent : '+name)
    return True

def build(registry,clones,only=None,progress=lambda s:None):
    registry=fed._safe(registry);clones=fed._safe(clones)
    data=fed.load_registry(registry)
    names=list(only) if only is not None else list(data['repositories'])
    if not names or len(set(names))!=len(names) or not set(names)<=set(data['repositories']):
        fail('Sélection de dépôts valide requise')
    if data.get('format')==fed.FORMAT_V2:
        for name in names:
            fed.require_private_route(data,name)
    record={'format':FORMAT,'registry':str(registry),'registry_digest':data['registry_digest'],
            'clones':str(clones),'repositories':{}}
    payload={}
    for i,name in enumerate(names,1):
        progress(f'{i}/{len(names)} : {name}')
        rec=data['repositories'][name]
        p,head=fed._checkout(clones,name)
        if fed._git(p,'status','--porcelain=v1','--untracked-files=all'):
            fail('Clone modifié ; revue avant documentation : '+name)
        rows,trees=fed._committed(p,head)
        if set(rows)!=set(rec['members']) or any(rows[s]['state_ref']!=rec['members'][s]['state_ref'] for s in rows):
            fail('Identités divergentes du registre : '+name)
        ready=host_ready(p,head,rec['baseline_commit'],name,individual=data.get('format')==fed.FORMAT_V2)
        if not ready and any(trees[s]!=rec['members'][s]['tree'] or rows[s]['surface_digest']!=rec['members'][s]['surface_digest'] for s in rows):
            fail('Baseline de migration divergente : '+name)
        paths={};payload[name]={}
        for rel,body in blocks(name,rows).items():
            old=_read_optional(p/rel)
            new=merge_block(old,body)
            paths[rel]={'before':_hash(old) if old is not None else None,'after':_hash(new)}
            payload[name][rel]=new
        record['repositories'][name]={'head':head,'host_metadata_present':ready,
                                     'members':sorted(rows),'files':paths}
    record['digest']=token(record)
    return record,payload,data


def generate(registry,clones,out,only=None,progress=lambda s:None):
    out=fed._safe(out);clones=fed._safe(clones);fed._outside_git(out)
    if out.exists() or out.is_relative_to(clones) or clones.is_relative_to(out):
        fail('Nouveau dossier de candidats privé et hors des clones requis')
    record,payload,data=build(registry,clones,only,progress)
    out.mkdir(parents=True)
    for name,docs in payload.items():
        for rel,content in docs.items():
            p=out/'repositories'/name/rel;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(content)
    lines=['# Candidat documentaire privé pour le hub',
           '', 'Projection du registre Manager vérifié; ne pas publier ni inscrire automatiquement dans un hub.',
           'Aucun registre réseau ni manifeste n’est modifié. Valider la visibilité et les autorités du hub avant adoption.',
           '', '| Dépôt | Membres |','|---|---|']
    for name,r in data['repositories'].items():
        lines.append('| '+name+' | '+', '.join(sorted(r['members']))+' |')
    (out/'HUB-DOCUMENTATION-CANDIDATE.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    fed._write_new(out/'plan.json',record)
    pending=sum(not r['host_metadata_present'] for r in record['repositories'].values())
    return {'status':'DOC_CANDIDATES_ONLY','repositories':len(payload),'files':sum(len(x) for x in payload.values()),
            'pending_bootstrap':pending,'plan':str(out/'plan.json'),'digest':record['digest'],
            'git_push':False,'note':'Régénérer après Bootstrap si les HEAD ont changé; ne pas copier avant.'}


def apply(plan_path,confirmation,progress=lambda s:None):
    path=fed._safe(plan_path);fed._outside_git(path)
    plan=fed._read(path)
    if plan.get('format')!=FORMAT or confirmation!=plan.get('digest') or token({k:v for k,v in plan.items() if k!='digest'})!=confirmation:
        fail('Plan documentaire ou confirmation invalide')
    rebuilt,payload,_=build(plan['registry'],plan['clones'],list(plan['repositories']),progress)
    if rebuilt!=plan:
        fail('Plan devenu périmé ; régénérer après vérification des HEAD')
    if not all(r['host_metadata_present'] for r in plan['repositories'].values()):
        fail('Bootstrap doit être posé avant la documentation des clones')
    root=Path(plan['clones']);backup=path.parent/'local-doc-backup'
    if backup.exists(): fail('Sauvegarde déjà présente : examiner avant reprise')
    ops=[]
    for name,docs in payload.items():
        for rel,new in docs.items():
            staged=_read_optional(path.parent/'repositories'/name/rel)
            if staged!=new: fail('Candidat altéré : '+name+'/'+rel)
            target=fed._safe(root/name/rel)
            old=_read_optional(target)
            before=plan['repositories'][name]['files'][rel]['before']
            if (_hash(old) if old is not None else None)!=before:
                fail('Document modifié après aperçu : '+name+'/'+rel)
            if old!=new: ops.append((name,rel,target,old,new))
    backup.mkdir()
    for name,rel,target,old,new in ops:
        if old is not None:
            f=backup/name/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(old)
    fed._write_new(backup/'receipt.json',{'plan_digest':confirmation,'files':[
        {'repository':n,'path':r,'existed':o is not None,'before':_hash(o) if o is not None else None,'after':_hash(v)} for n,r,t,o,v in ops]})
    applied=[]
    try:
        for name,rel,target,old,new in ops:
            if _read_optional(target)!=old: fail('Document modifié pendant la pose : '+name+'/'+rel)
            target.parent.mkdir(parents=True,exist_ok=True)
            # Replace only a fully written sibling; no partial content writes.
            with tempfile.TemporaryDirectory(prefix='.kristal-doc-',dir=target.parent) as tmp:
                staged=Path(tmp)/'document';staged.write_bytes(new)
                if old is None: os.link(staged,target)
                else: os.replace(staged,target)
            applied.append((target,old,new))
            if _read_optional(target)!=new: fail('Vérification de pose échouée')
    except Exception:
        for target,old,new in reversed(applied):
            if _read_optional(target)!=new:
                fail('Restauration interrompue (conflit concurrent) ; sauvegarde : '+str(backup))
            if old is None:target.unlink()
            else:target.write_bytes(old)
        raise
    return {'status':'LOCAL_DOCS_UPDATED','changed_files':len(ops),'repositories':len(payload),
            'backup':str(backup),'git_add':False,'git_commit':False,'git_push':False}


def main(argv=None):
    import sys
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('generate')
    a.add_argument('--registry',type=Path,default=fed.default_registry())
    a.add_argument('--clones',type=Path,default=fed.default_clones())
    a.add_argument('--out',type=Path,required=True)
    a.add_argument('--only',action='append',help='Dépôt privé du registre chargé')
    a=sub.add_parser('apply')
    a.add_argument('--plan',type=Path,required=True)
    a.add_argument('--confirm-digest',required=True)
    args=p.parse_args(argv)
    try:
        progress=lambda s:print(s,file=sys.stderr,flush=True)
        result=(generate(args.registry,args.clones,args.out,args.only,progress) if args.action=='generate'
                else apply(args.plan,args.confirm_digest,progress))
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    except (ManagerError,OSError,ValueError,KeyError,TypeError) as exc:
        p.exit(2,'ERREUR : '+str(exc)+'\n')


if __name__=='__main__':
    raise SystemExit(main())
