"""Standard-library integration tests using 45 disposable real Git repositories."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from kristal_manager import github_federation as fed
from kristal_manager.core import ManagerError


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], stderr=subprocess.PIPE,
                                   encoding='utf8').strip()


def index(rows):
    projection = {'format': 'kristal.github-collection-index/1.0',
                  'kristals': sorted(rows, key=lambda r: r['slug'])}
    return {**projection, 'count': len(rows), 'index_digest': fed._hash(fed._canonical(projection))}


class FederationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.clones = cls.root / 'clones'
        cls.clones.mkdir()
        cls.registry = cls.root / 'state' / 'registry.json'
        cls.original_rows, cls.original_trees = fed.source()
        cls.trees = {}
        remaining = iter(sorted(set(cls.original_rows) - set(fed.INDIVIDUAL)))
        cls.mapping = {}
        for name, count in fed.REPOS.items():
            members = (name[8:],) if name.startswith('kristal-') else tuple(next(remaining) for _ in range(count))
            cls.mapping[name] = members
            p = cls.clones / name
            p.mkdir()
            git(p, 'init', '-b', 'main')
            git(p, 'config', 'user.email', 'fixture@example.invalid')
            git(p, 'config', 'user.name', 'Fixture')
            git(p, 'config', 'core.autocrlf', 'false')
            git(p, 'remote', 'add', 'origin', 'https://github.com/' + fed.OWNER + '/' + name + '.git')
            for slug in members:
                f = p / 'kristals' / slug / 'README.md'
                f.parent.mkdir(parents=True)
                f.write_text('fixture ' + slug, encoding='utf8')
            (p/'kristals/index.json').write_text(json.dumps(index([cls.original_rows[s] for s in members])), encoding='utf8')
            git(p, 'add', '.')
            git(p, 'commit', '-m', 'fixture')
            for slug in members:
                cls.trees[slug] = git(p, 'rev-parse', 'HEAD:kristals/' + slug)
        cls.source_patch = patch.object(fed, 'source', return_value=(cls.original_rows, cls.trees))
        cls.source_patch.start()
        # The managed test runner may put TMPDIR inside its enclosing Git
        # workspace. Ignore only that outer test container, not nested clones.
        original_outside = fed._outside_git
        def test_outside(path):
            if path.is_relative_to(cls.root):
                if any((x / '.git').exists() for x in (path, *path.parents) if x.is_relative_to(cls.root)):
                    raise ManagerError('Inside fixture Git checkout')
            else:
                original_outside(path)
        cls.outside_patch = patch.object(fed, '_outside_git', side_effect=test_outside)
        cls.outside_patch.start()
        fed.bootstrap(cls.clones, cls.registry)

    @classmethod
    def tearDownClass(cls):
        cls.source_patch.stop()
        cls.outside_patch.stop()
        cls.temp.cleanup()

    def test_01_anchor_and_counts(self):
        self.assertEqual(len(self.original_rows), 127)
        self.assertEqual(len(self.original_trees), 127)
        self.assertEqual(len(fed.REPOS), 45)
        self.assertEqual(sum(fed.GROUPS.values()), 105)
        data = fed.load_registry(self.registry)
        self.assertFalse(data['remote_checked'])
        self.assertEqual(len(data['repositories']), 45)

    def test_02_exact_routing_and_unknown(self):
        self.assertEqual(fed.route(self.registry, ['ai','zoology']),
                         {'kristal-ai':['ai'], 'kristal-zoology':['zoology']})
        self.assertEqual(len(fed.route(self.registry, list(self.original_rows))), 45)
        with self.assertRaises(ManagerError):
            fed.route(self.registry, ['unknown'])
        with self.assertRaises(ManagerError):
            fed.route(self.registry, ['ai','ai'])

    def test_03_audit_and_dirty(self):
        status = fed.audit(self.clones, self.registry)
        self.assertEqual(status['blocked'], 0)
        self.assertTrue(all(x['status'] == 'BASELINE' for x in status['repositories']))
        p = self.clones/'kristal-ai'/'untracked.txt'
        try:
            p.write_text('local')
            result = fed.audit(self.clones, self.registry)
            self.assertTrue(next(x for x in result['repositories'] if x['repository']=='kristal-ai')['dirty'])
        finally:
            p.unlink()

    def test_04_refuse_wrong_origin_and_no_registry(self):
        p = self.clones/'kristal-ai'
        old = git(p,'remote','get-url','origin')
        target = self.root/'wrong-registry.json'
        try:
            git(p,'remote','set-url','origin','https://github.com/elsewhere/kristal-ai.git')
            with self.assertRaises(ManagerError):
                fed.bootstrap(self.clones, target)
            self.assertFalse(target.exists())
        finally:
            git(p,'remote','set-url','origin', old)

    def test_05_no_overwrite_and_digest(self):
        before = self.registry.read_bytes()
        with self.assertRaises(ManagerError):
            fed.bootstrap(self.clones, self.registry)
        self.assertEqual(before, self.registry.read_bytes())
        data = json.loads(before)
        data['repositories']['kristal-ai']['baseline_commit'] = 'a'*40
        with self.assertRaises(ManagerError):
            fed._validate_registry(data)

    def test_06_clone_refusal_stops(self):
        target = self.root/'remote-registry.json'
        with patch.object(fed,'_private_remote', side_effect=ManagerError('refus')) as check:
            with self.assertRaises(ManagerError):
                fed.bootstrap(self.clones, target, clone=True, delay=0)
            self.assertEqual(check.call_count, 1)
            self.assertFalse(target.exists())

    def test_07_stage_preview_only_and_wrong_route(self):
        out = self.root/'candidates'
        result = fed.stage(self.registry, self.root/'locals', Path('kit.py'), out,
                           ['ai','zoology'])
        self.assertEqual(result['status'], 'ROUTING_PREVIEW')
        self.assertFalse(out.exists())
        with self.assertRaises(ManagerError):
            fed.local_sync(self.registry, self.clones, out, 'kristal-ai', ['zoology'])

    def test_08_unprovisioned_cannot_copy(self):
        from kristal_manager.private_collection_sync import _private_checkout
        p = self.clones/'kristal-ai'
        with self.assertRaises(ManagerError):
            _private_checkout(p)
        with self.assertRaises(ManagerError):
            _private_checkout(p, fed.OWNER + '/kristal-ai')

    def test_09_not_private_remote_refused(self):
        with patch.object(fed, '_run', return_value=json.dumps({'full_name':fed.OWNER+'/kristal-ai',
                'private':False,'visibility':'public','default_branch':'main'})):
            with self.assertRaises(ManagerError):
                fed._private_remote('kristal-ai')

    def test_10_changed_commit_blocks_initial_registration(self):
        p = self.clones/'kristal-ai'
        original = git(p,'rev-parse','HEAD')
        target = self.root/'advanced-registry.json'
        try:
            (p/'kristals/ai/README.md').write_text('changed')
            git(p,'add','.')
            git(p,'commit','-m','change fixture')
            with self.assertRaises(ManagerError):
                fed.bootstrap(self.clones, target)
            self.assertFalse(target.exists())
            status = fed.audit(self.clones,self.registry)
            rec=next(x for x in status['repositories'] if x['repository']=='kristal-ai')
            self.assertEqual(rec['changed_members'], ['ai'])
        finally:
            git(p,'reset','--hard',original)  # disposable test fixture ONLY

    def test_11_guarded_copy_and_rollback(self):
        from kristal_manager.private_collection_sync import rollback_private_sync
        from kristal_manager.publication_stage import POLICY
        def surface(root, slug, text):
            row = self.original_rows[slug]
            state = {'artifact_type':'kristal_state_snapshot', 'schema_version':'9.0',
                     'state_ref':row['state_ref'], 'logical_commitment':row['state_logical_commitment']}
            member = root/'kristals'/slug
            (member/'.kristal').mkdir(parents=True, exist_ok=True)
            (member/'README.md').write_bytes(text.encode('utf8'))
            (member/'state.json').write_bytes(json.dumps(state).encode())
            files = []
            for path, role in [('README.md','readme'),('state.json','state_snapshot')]:
                b = (member/path).read_bytes()
                files.append({'path':path,'role':role,'size':len(b),'sha256':fed._hash(b)})
            proj={'format':'kristal.github-private-read-surface/1.0', 'slug':slug,
                  'state_ref':row['state_ref'],'state_logical_commitment':row['state_logical_commitment'],
                  'entrypoint':'README.md','files':files,'materialization_objects':[]}
            new = {**row, 'entrypoint':'kristals/'+slug+'/README.md','surface_digest':fed._hash(fed._canonical(proj)),
                   'file_count':len(files),'total_bytes':sum(x['size'] for x in files),'materialization_object_count':0}
            manifest={'format':'kristal.github-sync-manifest/1.0','read_surface_format':proj['format'],
                      'slug':slug,'target_root':'kristals/'+slug,'entrypoint':'README.md',
                      'state_ref':new['state_ref'],'state_logical_commitment':new['state_logical_commitment'],
                      'surface_digest':new['surface_digest'],'file_count':new['file_count'],'total_bytes':new['total_bytes'],
                      'materialization_object_count':0,'files':files,'policy':POLICY}
            (member/'.kristal/sync-manifest.json').write_text(json.dumps(manifest), encoding='utf8')
            return new
        name='kristals-formal-sciences'
        p=self.clones/name
        first, second=self.mapping[name]
        original=git(p,'rev-parse','HEAD')
        candidate=self.root/'valid-candidate'
        try:
            rows=[surface(p, first,'old first'),surface(p,second,'unselected')]
            (p/'kristals/index.json').write_text(json.dumps(index(rows)),encoding='utf8')
            (p/'.kristal/bindings').mkdir(parents=True)
            node={'schema_version':'10.0','artifact_type':'kristal_node_manifest','node_id':'fixture-node',
                  'roles':['collection'],'bindings':[{'binding_id':'fixture-binding','descriptor':'.kristal/bindings/github.json'}]}
            binding={'schema_version':'10.0','artifact_type':'kristal_host_binding','node_id':'fixture-node',
                     'binding_id':'fixture-binding','profile':{'id':'kristal.host/github'},
                     'resource':{'visibility':'private','kind':'repository','locator':'github://'+fed.OWNER+'/'+name}}
            for f, content in [('.kristal/node.json',node),('.kristal/bindings/github.json',binding),
                               ('.kristal/capabilities.json',{'schema_version':'10.0','artifact_type':'kristal_v10_capabilities'})]:
                (p/f).write_text(json.dumps(content),encoding='utf8')
            git(p,'add','.')
            git(p,'commit','-m','fixture provisioned')
            current=git(p,'rev-parse','HEAD')
            new=surface(candidate,first,'new first')
            (candidate/'kristals/index.json').write_text(json.dumps(index([new])),encoding='utf8')
            plan=fed.local_sync(self.registry,self.clones,candidate,name,[first])
            self.assertEqual(plan['preserved_count'],1)
            with patch.object(fed,'_private_remote',return_value={}), patch.object(fed,'_remote_head',return_value=current):
                receipt=fed.local_sync(self.registry,self.clones,candidate,name,[first],apply=True,token=plan['plan_token'])
            self.assertEqual(receipt['status'],'COPIED_LOCAL_ONLY')
            self.assertEqual((p/'kristals'/first/'README.md').read_text(),'new first')
            self.assertEqual((p/'kristals'/second/'README.md').read_text(),'unselected')
            self.assertEqual(git(p,'rev-parse','HEAD'),current)
            rollback_private_sync(receipt=Path(receipt['backup_receipt']))
            self.assertEqual((p/'kristals'/first/'README.md').read_text(),'old first')
            self.assertEqual(git(p,'status','--porcelain'),'')
        finally:
            git(p,'reset','--hard',original) # fixture only


if __name__ == '__main__':
    unittest.main()
