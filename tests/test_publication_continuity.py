"""Exact-object continuity tests on disposable repositories; no network."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest
from kristal_manager.core import ManagerError
from kristal_manager.publication_stage import _hash,_canonical,POLICY
from kristal_manager.private_collection_sync import plan_private_sync,apply_private_sync,rollback_private_sync
from kristal_manager.publication_continuity import inspect_committed_transition,assert_continuity

REPO='operator/kristal-private'
SLUG='example'
STATE='urn:kristal:state:example'
COMMITMENT={'profile':'kristal.state-commitment/jcs-sha256-v1','digest':'sha256:'+'a'*64}


def git(root,*args):
    return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.PIPE,encoding='utf8').strip()


def put(root,path,value):
    f=root/path
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode('utf8'))


def member(root,slug=SLUG,*,full=False,extra=True,version='a'):
    p=root/'kristals'/slug
    if p.exists(): shutil.rmtree(p)
    state={'artifact_type':'kristal_state_snapshot','schema_version':'9.0','state_ref':STATE+(':'+slug if slug!=SLUG else ''),
           'logical_commitment':COMMITMENT}
    files={'README.md':(version.encode(),'readme'),'state/state-snapshot.json':(json.dumps(state).encode(),'state_snapshot')}
    if full:
        files.update({'AI_START_HERE.md':(b'AI','entrypoint'),'AI_MANIFEST.json':(b'{}','ai_manifest'),
                      'ai/INDEX.json':(b'{"materialization_blobs":[]}','ai_index')})
    if extra: files['docs/keep.md']=(b'docs','documentation')
    entries=[]
    for path,(blob,role) in sorted(files.items()):
        put(p,path,blob)
        entries.append({'path':path,'role':role,'size':len(blob),'sha256':_hash(blob)})
    form='kristal.github-read-surface/1.0' if full else 'kristal.github-private-read-surface/1.0'
    entry='AI_START_HERE.md' if full else 'README.md'
    proj={'format':form,'slug':slug,'state_ref':state['state_ref'],'state_logical_commitment':COMMITMENT,
          'entrypoint':entry,'files':entries,'materialization_objects':[]}
    common={'slug':slug,'state_ref':state['state_ref'],'state_logical_commitment':COMMITMENT,
            'surface_digest':_hash(_canonical(proj)),'file_count':len(entries),
            'total_bytes':sum(f['size'] for f in entries),'materialization_object_count':0}
    put(p,'.kristal/sync-manifest.json',{'format':'kristal.github-sync-manifest/1.0','read_surface_format':form,
         'target_root':'kristals/'+slug,'entrypoint':entry,'files':entries,'policy':POLICY,**common})
    return {'path':'kristals/'+slug,'entrypoint':'kristals/'+slug+'/'+entry,'title':slug,**common}


def index(root,rows):
    proj={'format':'kristal.github-collection-index/1.0','kristals':sorted(rows,key=lambda x:x['slug'])}
    put(root,'kristals/index.json',{**proj,'count':len(rows),'index_digest':_hash(_canonical(proj))})


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.clone=self.root/'kristal-private'
        self.clone.mkdir()
        self.candidate=self.root/'candidate'
        self.candidate.mkdir()
        git(self.clone,'init','-b','main')
        git(self.clone,'config','user.name','Test')
        git(self.clone,'config','user.email','test@example.invalid')
        git(self.clone,'config','core.autocrlf','false')
        git(self.clone,'remote','add','origin','https://github.com/'+REPO+'.git')
        put(self.clone,'.kristal/node.json',{'schema_version':'10.0','artifact_type':'kristal_node_manifest',
            'node_id':'node','roles':['collection'],'bindings':[{'binding_id':'binding','descriptor':'.kristal/bindings/github.json'}]})
        put(self.clone,'.kristal/capabilities.json',{'schema_version':'10.0','artifact_type':'kristal_v10_capabilities'})
        put(self.clone,'.kristal/bindings/github.json',{'schema_version':'10.0','artifact_type':'kristal_host_binding',
            'node_id':'node','binding_id':'binding','profile':{'id':'kristal.host/github'},
            'resource':{'kind':'repository','visibility':'private','locator':'github://'+REPO}})

    def tearDown(self):
        self.temp.cleanup()

    def prepare(self, *, base_full=False,new_full=False,base_extra=True,new_extra=True):
        index(self.clone,[member(self.clone,full=base_full,extra=base_extra),member(self.clone,'neighbor')])
        git(self.clone,'add','.')
        git(self.clone,'commit','-m','base')
        self.base=git(self.clone,'rev-parse','HEAD')
        index(self.candidate,[member(self.candidate,full=new_full,extra=new_extra,version='b')])

    def plan(self):
        return plan_private_sync(candidate=self.candidate,checkout=self.clone,slugs=[SLUG],expected_repository=REPO)

    def apply(self,plan,legacy=False):
        return apply_private_sync(candidate=self.candidate,checkout=self.clone,slugs=[SLUG],
             expected_repository=REPO,expected_token=plan['plan_token'],allow_retire=legacy)

    def commit(self,extra=None):
        if extra: put(self.clone,'unapproved.txt',b'outside')
        git(self.clone,'add','.')
        git(self.clone,'commit','-m','selected update')
        return git(self.clone,'rev-parse','HEAD')

    def inspect(self,commit):
        return inspect_committed_transition(self.clone,base_commit=self.base,candidate_commit=commit,slugs=[SLUG],repository=REPO)

    def assert_no_copy(self,plan):
        with self.assertRaisesRegex(ManagerError,'Continuité bloquée'):
            self.apply(plan,legacy=True)
        self.assertEqual(git(self.clone,'rev-parse','HEAD'),self.base)
        self.assertFalse(git(self.clone,'status','--porcelain'))
        self.assertFalse((self.root/'KRISTAL-PRIVATE-SYNC-BACKUPS').exists())

    def test_same_profile_update_and_exact_commit(self):
        self.prepare()
        plan=self.plan()
        observation=assert_continuity(plan['publication_continuity'])
        self.assertEqual(observation['status'],'CONTINUITY_OK')
        self.assertEqual(observation['members'][0]['changes']['modified'],['README.md'])
        self.assertIsNone(observation['candidate_commit'])
        receipt=self.apply(plan)
        self.assertEqual(receipt['publication_continuity']['digest'],observation['digest'])
        self.assertEqual((self.clone/'kristals/example/README.md').read_bytes(),b'b')
        commit=self.commit()
        actual=assert_continuity(self.inspect(commit))
        self.assertEqual(actual['candidate_commit'],commit)
        self.assertIs(actual['qualification_established'],False)
        self.assertIs(actual['publication_authorized'],False)
        self.assertEqual(actual['members'][0]['candidate']['commit'],commit)
        self.assertFalse(git(self.clone,'status','--porcelain'))

    def test_same_profile_retire_never_allowed_by_legacy_checkbox(self):
        self.prepare(new_extra=False)
        plan=self.plan()
        self.assertEqual(plan['publication_continuity']['members'][0]['changes']['retired'],['docs/keep.md'])
        self.assertEqual(plan['publication_continuity']['status'],'REVIEW_REQUIRED')
        self.assert_no_copy(plan)

    def test_profile_reduction_blocked(self):
        self.prepare(base_full=True,new_full=False)
        self.assert_no_copy(self.plan())

    def test_profile_expansion_blocked(self):
        self.prepare(base_full=False,new_full=True)
        self.assert_no_copy(self.plan())

    def test_additive_file_allowed_without_retire(self):
        self.prepare(base_extra=False,new_extra=True)
        p=self.plan()
        self.assertEqual(assert_continuity(p['publication_continuity'])['members'][0]['changes']['added'],['docs/keep.md'])
        result=self.apply(p)
        self.assertEqual(result['status'],'COPIED_LOCAL_ONLY')
        restored=rollback_private_sync(receipt=Path(result['backup_receipt']))
        self.assertEqual(restored['status'],'RESTORED_LOCAL_ONLY')
        self.assertFalse(git(self.clone,'status','--porcelain'))

    def test_retrospective_unapproved_path_rejected(self):
        self.prepare()
        self.apply(self.plan())
        commit=self.commit(extra=True)
        with self.assertRaisesRegex(ManagerError,'hors périmètre'):
            self.inspect(commit)

    def test_exact_commit_wrong_base_rejected(self):
        self.prepare()
        self.apply(self.plan())
        commit=self.commit()
        with self.assertRaises(ManagerError):
            inspect_committed_transition(self.clone,base_commit='f'*40,candidate_commit=commit,slugs=[SLUG],repository=REPO)

    def test_candidate_tampering_invalidates_token(self):
        self.prepare()
        p=self.plan()
        index(self.candidate,[member(self.candidate,version='c')])
        with self.assertRaisesRegex(ManagerError,'Prévisualisation périmée'):
            self.apply(p)
        self.assertFalse(git(self.clone,'status','--porcelain'))

    def test_report_digest_tamper(self):
        self.prepare()
        report=self.plan()['publication_continuity']
        report['publication_authorized']=True
        with self.assertRaises(ManagerError):
            assert_continuity(report)

    def test_hidden_worktree_drift_rejected(self):
        self.prepare()
        for path in ['kristals/index.json','kristals/example/README.md','kristals/example/.kristal/sync-manifest.json']:
            git(self.clone,'update-index','--assume-unchanged',path)
        row=member(self.clone,version='hidden')
        neighbor=member(self.clone,'neighbor')
        index(self.clone,[row,neighbor])
        self.assertFalse(git(self.clone,'status','--porcelain'))
        with self.assertRaisesRegex(ManagerError,'octets commités'):
            self.plan()

if __name__=='__main__':
    unittest.main()
