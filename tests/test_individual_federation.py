"""Offline regression tests for the v2 routing and private-owner path.

No GitHub writes, real credentials, or qualification evidence. Owner-path tests
use temporary Git objects and simulated read-only GitHub responses.
"""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kristal_manager import github_federation as fed
from kristal_manager import current_federation as current
from kristal_manager import private_owner_gate as gate
from kristal_manager import visibility_observation as visibility
from kristal_manager.core import ManagerError

# The preceding continuity overlay's real Git fixtures are required baseline.
from test_publication_continuity import git, put, member, index


def seal(value):
    value['registry_digest']=fed._hash(fed._canonical({k:v for k,v in value.items() if k!='registry_digest'}))
    return value


def v2_registry():
    rows,trees=fed.source()
    repos={}
    for slug,row in rows.items():
        name='kristal-'+slug
        source_name=name if slug in fed.INDIVIDUAL else 'kristals-formal-sciences'
        repos[name]={'baseline_commit':'a'*40,'visibility':'private',
                     'members':{slug:{'tree':trees[slug],'state_ref':row['state_ref'],
                                      'surface_digest':row['surface_digest']}},
                     'provenance':{'repository':fed.OWNER+'/'+source_name,'commit':'a'*40},
                     'categories':[] if slug in fed.INDIVIDUAL else ['formal-sciences']}
    return seal({'format':fed.FORMAT_V2,'owner':fed.OWNER,'source_repository':fed.SOURCE,
                 'source_revision':fed.REVISION,'created_at':'2026-12-28T00:00:00+00:00',
                 'remote_checked':True,'parent_registry_digest':'sha256:'+'a'*64,'repositories':repos})


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.path=self.root/'registry-v2.json'
        self.doc=v2_registry()
        self.write()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self):
        self.path.write_text(json.dumps(seal(self.doc)),encoding='utf8')

    def test_routes_are_exact_and_individual(self):
        d=fed.load_registry(self.path)
        slugs=list(fed.source()[0])
        self.assertEqual(len(fed.route(self.path,slugs)),127)
        self.assertEqual(fed.route(self.path,['k-monetary-system']),{'kristal-k-monetary-system':['k-monetary-system']})
        self.assertEqual(fed.registry_visibility(d,'kristal-k-monetary-system'),'private')

    def test_incomplete_registry_even_resealed(self):
        del self.doc['repositories']['kristal-k-monetary-system']
        self.write()
        with self.assertRaises(ManagerError):fed.load_registry(self.path)

    def test_state_identity_even_resealed(self):
        self.doc['repositories']['kristal-k-monetary-system']['members']['k-monetary-system']['state_ref']='wrong'
        self.write()
        with self.assertRaises(ManagerError):fed.load_registry(self.path)

    def test_visibility_unchecked_cannot_activate(self):
        self.doc['remote_checked']=False
        self.write()
        with self.assertRaises(ManagerError):fed.load_registry(self.path)

    def test_reject_multimember_route(self):
        self.doc['repositories']['kristal-k-monetary-system']['members']['extra']={}
        self.write()
        with self.assertRaises(ManagerError):fed.load_registry(self.path)

    def test_public_route_read_but_never_private_stage_or_copy(self):
        repo='kristal-k-monetary-system'
        self.doc['repositories'][repo]['visibility']='public'
        self.write()
        d=fed.load_registry(self.path)
        self.assertEqual(fed.route(self.path,['k-monetary-system']),{repo:['k-monetary-system']})
        with patch.object(fed,'_run',return_value=json.dumps({'full_name':fed.OWNER+'/'+repo,
                'private':False,'visibility':'public','default_branch':'main'})):
            self.assertFalse(fed._registry_remote(d,repo)['private'])
            with self.assertRaises(ManagerError):fed._private_remote(repo)
        with self.assertRaisesRegex(ManagerError,'public'):
            fed.stage(self.path,self.root/'sources',self.root/'kit.py',self.root/'out',['k-monetary-system'],write=True)
        self.assertFalse((self.root/'out').exists())
        with self.assertRaisesRegex(ManagerError,'public'):
            fed.local_sync(self.path,self.root/'clones',self.root/'candidate',repo,['k-monetary-system'],apply=True)

    def test_v2_artifact_requires_explicit_activation_marker(self):
        base=self.root/'Kristal/github-federation'
        base.mkdir(parents=True)
        target=base/'registry-v2.json'
        target.write_bytes(self.path.read_bytes())
        marker=base/'active-registry.json'
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.root)}), patch.object(fed,'_outside_git'):
            self.assertEqual(fed.default_registry(),base/'registry.json')
            marker.write_text(json.dumps({'format':'koa.manager.github-federation-active/1.0',
                'registry':str(target),'registry_digest':self.doc['registry_digest']}),encoding='utf8')
            self.assertEqual(fed.default_registry(),target.resolve())
            marker.write_text('{}',encoding='utf8')
            with self.assertRaises(ManagerError):fed.default_registry()

    def test_no_old_group_writes_after_v2_activation(self):
        d=fed.load_registry(self.path)
        old={'format':fed.FORMAT,'repositories':{
            'kristals-formal-sciences':{'members':{'mathematics':{'state_ref':'irrelevant'}}},
            'kristal-k-monetary-system':{'members':deepcopy(d['repositories']['kristal-k-monetary-system']['members'])}}}
        with patch.object(fed,'default_registry',return_value=self.path):
            with self.assertRaises(ManagerError):fed.require_private_route(old,'kristals-formal-sciences')
            fed.require_private_route(old,'kristal-k-monetary-system')
            fed.require_private_route(d,'kristal-k-monetary-system')
        with patch.object(fed,'default_registry',return_value=self.root/'registry.json'):
            with self.assertRaisesRegex(ManagerError,'activation'):fed.require_private_route(d,'kristal-k-monetary-system')
        self.doc['repositories']['kristal-k-monetary-system']['visibility']='public'
        self.write()
        with patch.object(fed,'default_registry',return_value=self.path):
            with self.assertRaises(ManagerError):fed.require_private_route(old,'kristal-k-monetary-system')

    def test_current_catalog_v2_scope_and_categories(self):
        d=fed.load_registry(self.path)
        def observe(clones,expected,remote):
            return {name:{'repository':fed.OWNER+'/'+name,'commit':r['baseline_commit'],
                          'index_digest':'sha256:'+'f'*64,'members':deepcopy(r['members']),
                          'visibility':r['visibility'],'categories':r['categories']}
                    for name,r in expected.items()}
        out=self.root/'current.json'
        with patch.object(fed,'_outside_git'),patch.object(current,'observe',side_effect=observe):
            doc=current.capture(self.root/'clones',out,seed=self.path)
        self.assertEqual(doc['format'],current.FORMAT_V2)
        self.assertEqual(len(doc['repositories']),127)
        self.assertEqual(current.routes(doc,['k-monetary-system']),{'k-monetary-system':fed.OWNER+'/kristal-k-monetary-system'})
        self.assertFalse(doc['remote_checked'])
        self.assertFalse(doc['publication_authorized'])


class OwnerGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.clones=self.root/'clones'
        self.repo='kristal-example'
        self.clone=self.clones/self.repo
        self.clone.mkdir(parents=True)
        self.full=fed.OWNER+'/'+self.repo
        self.path=self.root/'registry.json'
        git(self.clone,'init','-b','main')
        git(self.clone,'config','user.name','Test')
        git(self.clone,'config','user.email','test@example.invalid')
        git(self.clone,'config','core.autocrlf','false')
        git(self.clone,'remote','add','origin','https://github.com/'+self.full+'.git')
        put(self.clone,'.kristal/node.json',{'schema_version':'10.0','artifact_type':'kristal_node_manifest',
            'node_id':'node','roles':['collection'],'bindings':[{'binding_id':'binding','descriptor':'.kristal/bindings/github.json'}]})
        put(self.clone,'.kristal/capabilities.json',{'schema_version':'10.0','artifact_type':'kristal_v10_capabilities'})
        put(self.clone,'.kristal/bindings/github.json',{'schema_version':'10.0','artifact_type':'kristal_host_binding',
            'node_id':'node','binding_id':'binding','profile':{'id':'kristal.host/github'},
            'resource':{'kind':'repository','visibility':'private','locator':'github://'+self.full}})
        row=member(self.clone)
        index(self.clone,[row])
        git(self.clone,'add','.')
        git(self.clone,'commit','-m','base')
        self.base=git(self.clone,'rev-parse','HEAD')
        self.tree=git(self.clone,'rev-parse','HEAD:kristals/example')
        self.doc={'format':fed.FORMAT,'registry_digest':'sha256:'+'a'*64,
                  'repositories':{self.repo:{'visibility':'private','members':{'example':{
                  'state_ref':row['state_ref'],'tree':self.tree,'surface_digest':row['surface_digest']}}}}}
        index(self.clone,[member(self.clone,version='b')])
        git(self.clone,'add','.')
        git(self.clone,'commit','-m','candidate')
        self.sha=git(self.clone,'rev-parse','HEAD')
        self.record={'repo':self.repo,'status':'LOCAL_COMMIT_PREPARED','parent':self.base,
                     'commit':self.sha,'path':str(self.clone),'slugs':['example']}
        self.login=fed.OWNER
        self.remote_head=self.base
        self.remote={'full_name':self.full,'visibility':'private','private':True,
                     'default_branch':'main','permissions':{'push':True}}
        # Preserve real local Git; intercept only GitHub metadata and minimal
        # routing fixture. Full 127-route validation covered in preceding tests.
        old_run=fed._run
        def run(args,timeout=60):
            if args[0]=='gh':
                if 'user' in args:return json.dumps({'login':self.login})
                if 'repos/'+self.full in args:return json.dumps(self.remote)
                if 'repos/'+self.full+'/git/ref/heads/main' in args:return json.dumps({'ref':'refs/heads/main','object':{'sha':self.remote_head}})
                raise AssertionError('Unexpected simulated remote request: '+str(args))
            return old_run(args,timeout)
        self.patches=[patch.object(fed,'load_registry',side_effect=lambda _:self.doc),
                      patch.object(fed,'default_registry',return_value=self.path),
                      patch.object(fed,'_outside_git'),patch.object(fed,'_run',side_effect=run)]
        for p in self.patches:p.start()

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    def request(self):
        return gate.request_for_commit(fed,self.clones,self.record,self.path)

    def verify(self,req):
        return gate.verify_request(fed,self.clones,self.record,self.path,owner_confirmation={
            'decision':gate.DECISION,'request_digest':req['request_digest']})

    def test_exact_owner_confirmation_is_not_qualification(self):
        req=self.request()
        self.assertFalse(req['publication_authorized'])
        v=self.verify(req)
        self.assertEqual(v['status'],gate.STATUS)
        self.assertFalse(v['qualification_established'])
        self.assertFalse(v['independent_qualification_verified'])
        self.assertEqual(git(self.clone,'rev-parse','HEAD'),self.sha)

    def test_remote_public_blocks_after_confirmation(self):
        req=self.request()
        self.remote.update(visibility='public',private=False)
        with self.assertRaises(ManagerError):self.verify(req)

    def test_declared_public_blocks_even_if_real_private(self):
        self.doc['format']=fed.FORMAT_V2
        self.doc['repositories'][self.repo]['visibility']='public'
        with self.assertRaises(gate.PrivateOwnerGateError):self.request()

    def test_remote_advanced_blocks_after_confirmation(self):
        req=self.request()
        self.remote_head='f'*40
        with self.assertRaises(gate.PrivateOwnerGateError):self.verify(req)

    def test_other_account_denied(self):
        self.login='unrelated-user'
        with self.assertRaises(gate.PrivateOwnerGateError):self.request()

    def test_wrong_confirmation_denied(self):
        req=self.request()
        req['request_digest']='sha256:'+'0'*64
        with self.assertRaises(gate.PrivateOwnerGateError):self.verify(req)

    def test_dirty_clone_denied(self):
        put(self.clone,'untracked.txt',b'not authorized')
        with self.assertRaises(ManagerError):self.request()


class VisibilityCandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.clones=self.root/'clones'
        self.slug='k-monetary-system'
        self.repo='kristal-'+self.slug
        self.clone=self.clones/self.repo
        self.clone.mkdir(parents=True)
        self.full=fed.OWNER+'/'+self.repo
        self.registry=self.root/'registry-v2.json'
        self.marker=self.root/'active-registry.json'
        git(self.clone,'init','-b','main')
        git(self.clone,'config','user.name','Test')
        git(self.clone,'config','user.email','test@example.invalid')
        git(self.clone,'config','core.autocrlf','false')
        git(self.clone,'remote','add','origin','https://github.com/'+self.full+'.git')
        put(self.clone,'.kristal/node.json',{'schema_version':'10.0','artifact_type':'kristal_node_manifest',
            'node_id':'node','roles':['collection'],'bindings':[{'binding_id':'binding','descriptor':'.kristal/bindings/github.json'}]})
        put(self.clone,'.kristal/capabilities.json',{'schema_version':'10.0','artifact_type':'kristal_v10_capabilities'})
        put(self.clone,'.kristal/bindings/github.json',{'schema_version':'10.0','artifact_type':'kristal_host_binding',
            'node_id':'node','binding_id':'binding','profile':{'id':'kristal.host/github'},
            'resource':{'kind':'repository','visibility':'public','locator':'github://'+self.full}})
        row=member(self.clone,self.slug,full=True)
        index(self.clone,[row]);git(self.clone,'add','.');git(self.clone,'commit','-m','fixture')
        self.sha=git(self.clone,'rev-parse','HEAD')
        self.remote_head=self.sha
        self.remote={'full_name':self.full,'visibility':'public','private':False,'default_branch':'main'}
        source,trees=fed.source()
        source[self.slug]['state_ref']=row['state_ref']
        p=patch.object(fed,'source',return_value=(source,trees));p.start();self.addCleanup(p.stop)
        self.doc=v2_registry()
        self.registry.write_text(json.dumps(self.doc),encoding='utf8')
        self.marker.write_text(json.dumps({'format':visibility.POINTER,'registry':str(self.registry),
                                          'registry_digest':self.doc['registry_digest']}),encoding='utf8')
        actual=fed._run
        def run(args,timeout=60):
            if args[0]=='gh':
                if 'user' in args:return json.dumps({'login':fed.OWNER})
                if 'repos/'+self.full in args:return json.dumps(self.remote)
                if 'repos/'+self.full+'/git/ref/heads/main' in args:
                    return json.dumps({'ref':'refs/heads/main','object':{'sha':self.remote_head}})
                raise AssertionError('Unexpected simulated GitHub request')
            return actual(args,timeout)
        for p in (patch.object(fed,'default_registry',return_value=self.registry),
                  patch.object(fed,'_outside_git'),patch.object(fed,'_run',side_effect=run)):
            p.start();self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_observation_does_not_change_active_registry(self):
        before=(self.registry.read_bytes(),self.marker.read_bytes(),git(self.clone,'rev-parse','HEAD'))
        p=visibility.plan(self.clones,self.repo,self.root/'candidate.json')
        candidate=p['candidate_registry']
        self.assertEqual(fed.registry_visibility(candidate,self.repo),'public')
        self.assertFalse(p['qualification_established'])
        self.assertFalse(p['publication_authorized'])
        self.assertFalse(p['active_registry_modified'])
        self.assertEqual(before,(self.registry.read_bytes(),self.marker.read_bytes(),git(self.clone,'rev-parse','HEAD')))
        self.assertEqual(fed.registry_visibility(fed.load_registry(self.registry),self.repo),'private')

    def test_observation_rejects_changed_remote(self):
        self.remote_head='f'*40
        with self.assertRaises(ValueError):
            visibility.plan(self.clones,self.repo,self.root/'candidate.json')
        self.assertFalse((self.root/'candidate.json').exists())


if __name__=='__main__':
    unittest.main()
