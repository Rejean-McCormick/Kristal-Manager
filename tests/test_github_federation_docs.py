"""Local documentation projections: no network dependencies."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import hashlib

from kristal_manager import github_federation_docs as docs
from kristal_manager import github_federation as fed
from kristal_manager.core import ManagerError


def git(p,*args):
    return subprocess.check_output(['git','-C',str(p),*args],stderr=subprocess.PIPE,encoding='utf8').strip()


class DocTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.clones=self.root/'clones';self.clones.mkdir()
        self.registry=self.root/'registry.json'
        p=self.clones/'kristal-ai';p.mkdir();self.p=p
        for args in [('init','-b','main'),('config','user.name','Fixture'),
                     ('config','user.email','fixture@example.invalid'),('config','core.autocrlf','false'),
                     ('remote','add','origin','https://github.com/'+fed.OWNER+'/kristal-ai.git')]:
            git(p,*args)
        self.original=b'# User-owned README\r\n\r\nOriginal note.\r\n'
        (p/'README.md').write_bytes(self.original)
        member=p/'kristals/ai';member.mkdir(parents=True)
        (member/'AI_START_HERE.md').write_bytes(b'fixture')
        row=fed.source()[0]['ai']
        idx={'format':'kristal.github-collection-index/1.0','kristals':[row]}
        idx.update(count=1,index_digest=docs.token(idx))
        (p/'kristals/index.json').write_bytes(json.dumps(idx).encode())
        git(p,'add','.');git(p,'commit','-m','fixture')
        base=git(p,'rev-parse','HEAD')
        self.data={'registry_digest':'sha256:fixture','repositories':{'kristal-ai':{
            'baseline_commit':base,'members':{'ai':{'tree':git(p,'rev-parse','HEAD:kristals/ai'),
            'state_ref':row['state_ref'],'surface_digest':row['surface_digest']}}}}}
        patcher=patch.object(fed,'load_registry',return_value=self.data);patcher.start();self.addCleanup(patcher.stop)
        old=fed._outside_git
        def fence(path):
            if path.is_relative_to(self.root):
                if any((x/'.git').exists() for x in (path,*path.parents) if x.is_relative_to(self.root)):
                    raise ManagerError('Inside fixture Git repository')
            else:old(path)
        patcher=patch.object(fed,'_outside_git',side_effect=fence);patcher.start();self.addCleanup(patcher.stop)

    def provision(self):
        p=self.p;node='urn:uuid:fixture'
        docs_={'.kristal/node.json':{'schema_version':'10.0','artifact_type':'kristal_node_manifest','roles':['collection'],
                'node_id':node,'bindings':[{'binding_id':'github-primary','descriptor':'.kristal/bindings/github.json'}]},
               '.kristal/bindings/github.json':{'schema_version':'10.0','artifact_type':'kristal_host_binding','node_id':node,
                'binding_id':'github-primary','profile':{'id':'kristal.host/github'},
                'resource':{'kind':'repository','visibility':'private','locator':'github://'+fed.OWNER+'/kristal-ai'}},
               '.kristal/capabilities.json':{'schema_version':'10.0','artifact_type':'kristal_v10_capabilities'}}
        ledger={}
        for rel,d in docs_.items():
            f=p/rel;f.parent.mkdir(parents=True,exist_ok=True)
            raw=json.dumps(d).encode();f.write_bytes(raw);ledger[rel]=hashlib.sha256(raw).hexdigest()
        (p/'.kristal/bootstrap-state.json').write_bytes(json.dumps({'artifact_type':'kristal_bootstrap_state','node_id':node,'managed_files':ledger}).encode())
        git(p,'add','.');git(p,'commit','-m','fixture adoption')

    def test_managed_block_preserves_and_is_idempotent(self):
        first=docs.merge_block(self.original,'Body')
        self.assertTrue(first.startswith(self.original))
        self.assertEqual(docs.merge_block(first,'Body'),first)
        self.assertEqual(docs.merge_block(first,'Changed').count(docs.BEGIN.encode()),1)
        with self.assertRaises(ManagerError):docs.merge_block(docs.END.encode(),'Body')

    def test_pending_plan_does_not_modify_clone_and_refuses_apply(self):
        result=docs.generate(self.registry,self.clones,self.root/'candidate')
        self.assertEqual(result['pending_bootstrap'],1)
        self.assertEqual(result['files'],5)
        self.assertEqual((self.p/'README.md').read_bytes(),self.original)
        self.assertFalse((self.p/'AGENTS.md').exists())
        with self.assertRaises(ManagerError):docs.apply(result['plan'],result['digest'])
        self.assertEqual(git(self.p,'status','--porcelain'),'')
        self.assertTrue((self.root/'candidate/HUB-DOCUMENTATION-CANDIDATE.md').exists())

    def test_bootstrap_and_apply_preserve_member_and_head(self):
        self.provision()
        baseline=git(self.p,'rev-parse','HEAD'); tree=git(self.p,'rev-parse','HEAD:kristals')
        result=docs.generate(self.registry,self.clones,self.root/'candidate')
        self.assertEqual(result['pending_bootstrap'],0)
        report=docs.apply(result['plan'],result['digest'])
        self.assertEqual(report['changed_files'],5)
        self.assertTrue((self.p/'README.md').read_bytes().startswith(self.original))
        self.assertEqual(git(self.p,'rev-parse','HEAD'),baseline)
        self.assertEqual(git(self.p,'rev-parse','HEAD:kristals'),tree)
        self.assertTrue((self.p/'docs/ai/INDEX.md').exists())
        self.assertTrue((Path(report['backup'])/'kristal-ai/README.md').exists())

    def test_tampered_candidate_is_refused(self):
        self.provision()
        result=docs.generate(self.registry,self.clones,self.root/'candidate')
        (self.root/'candidate/repositories/kristal-ai/README.md').write_text('tampered',encoding='utf8')
        with self.assertRaises(ManagerError):docs.apply(result['plan'],result['digest'])
        self.assertEqual((self.p/'README.md').read_bytes(),self.original)
        self.assertEqual(git(self.p,'status','--porcelain'),'')

    def test_stale_candidate_refused_after_host_adoption(self):
        result=docs.generate(self.registry,self.clones,self.root/'candidate')
        self.provision()
        with self.assertRaises(ManagerError):docs.apply(result['plan'],result['digest'])
        self.assertEqual((self.p/'README.md').read_bytes(),self.original)

    def test_non_bootstrap_first_commit_blocks(self):
        (self.p/'README.md').write_text('unexpected',encoding='utf8')
        git(self.p,'add','README.md');git(self.p,'commit','-m','unplanned')
        with self.assertRaises(ManagerError):docs.generate(self.registry,self.clones,self.root/'candidate')


if __name__=='__main__':
    unittest.main()
