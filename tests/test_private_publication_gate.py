"""Ephemeral TEST-ONLY keys and receipts; never operational authorities."""
import base64, datetime as dt, hashlib, json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from kristal_manager import private_publication_gate as g
def keytext(key):return base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
def envelope(payload,key):return {'payload':payload,'signature':base64.b64encode(key.sign(g.canonical(payload))).decode()}
class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.home=self.root/'policy';self.home.mkdir()
        self.clones=self.root/'clones';self.clones.mkdir();self.fed=SimpleNamespace(_safe=lambda p:Path(p).resolve(),_outside_git=lambda p:None)
        self.commit='b'*40;self.req={'format':g.REQUEST_FORMAT,'repository':'Owner/test','base_commit':'a'*40,'candidate_commit':self.commit,'slugs':['test'],'continuity_digest':'sha256:'+'2'*64,'operation':'PRIVATE_GITHUB_PUSH'}
        self.obs={'request':self.req,'request_digest':g.digest(self.req)}
        self.qk=Ed25519PrivateKey.generate();self.ak=Ed25519PrivateKey.generate()
        self.trust={'format':g.TRUST_FORMAT,'policy_id':'TEST-ONLY','qualifier_public_key':keytext(self.qk),'approver_public_key':keytext(self.ak),'allowed_repositories':['Owner/test']}
        self.pin=g.digest(self.trust);self.write('trust.json',self.trust)
        now=dt.datetime.now(dt.timezone.utc);window={'issued_at':(now-dt.timedelta(minutes=1)).isoformat().replace('+00:00','Z'),'expires_at':(now+dt.timedelta(minutes=30)).isoformat().replace('+00:00','Z')}
        self.rev={'format':g.REV_FORMAT,'policy_id':'TEST-ONLY','revoked_receipt_ids':[],**window};self.write('revocations.json',envelope(self.rev,self.ak))
        data=b'{"fixture":"not real qualification evidence"}';ed='sha256:'+hashlib.sha256(data).hexdigest();self.ev=self.home/'evidence'/(ed[7:]+'.json');self.ev.parent.mkdir();self.ev.write_bytes(data)
        q={'format':g.QUAL_FORMAT,'policy_id':'TEST-ONLY','receipt_id':'fixture-qual','request_digest':self.obs['request_digest'],'result':'PASS','evidence_digest':ed,**window};qenv=envelope(q,self.qk);self.write('qualifications/'+self.commit+'.json',qenv)
        self.auth={'format':g.AUTH_FORMAT,'policy_id':'TEST-ONLY','receipt_id':'fixture-auth','request_digest':self.obs['request_digest'],'qualification_receipt_digest':g.digest(qenv),'decision':'AUTHORIZE',**window};self.write('authorizations/'+self.commit+'.json',envelope(self.auth,self.ak))
    def tearDown(self):self.tmp.cleanup()
    def write(self,name,obj):
        p=self.home/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj),encoding='utf8')
    def verify(self,**kw):
        with patch.object(g,'request_for_commit',return_value=self.obs):
            return g.verify_request(self.fed,self.clones,{},policy_dir=self.home,trust_pin=self.pin,**kw)
    def test_valid_fixture(self):self.assertEqual(self.verify()['status'],'PRIVATE_POLICY_RECEIPTS_VERIFIED')
    def test_changed_request(self):
        self.obs['request_digest']='sha256:'+'0'*64
        with self.assertRaises(g.PrivateGateError):self.verify()
    def test_tampered_evidence(self):
        self.ev.write_text('tampered')
        with self.assertRaises(g.PrivateGateError):self.verify()
    def test_revocation(self):
        self.rev['revoked_receipt_ids']=['fixture-auth'];self.write('revocations.json',envelope(self.rev,self.ak))
        with self.assertRaises(g.PrivateGateError):self.verify()
    def test_wrong_signature(self):
        self.write('authorizations/'+self.commit+'.json',envelope(self.auth,self.qk))
        with self.assertRaises(g.PrivateGateError):self.verify()
    def test_same_key(self):
        self.trust['approver_public_key']=self.trust['qualifier_public_key'];self.pin=g.digest(self.trust);self.write('trust.json',self.trust)
        with self.assertRaises(g.PrivateGateError):self.verify()
    def test_overlap(self):
        with self.assertRaises(g.PrivateGateError):self.verify(protected_roots=(self.home,))
    def test_expired(self):
        self.auth['expires_at']='2020-01-01T00:00:00Z';self.write('authorizations/'+self.commit+'.json',envelope(self.auth,self.ak))
        with self.assertRaises(g.PrivateGateError):self.verify()
if __name__=='__main__':unittest.main(verbosity=2)
