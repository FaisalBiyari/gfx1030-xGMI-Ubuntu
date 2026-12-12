#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only workload evidence and capture regressions; no GPU libraries."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "validation"))
import workload_evidence as e
import capture_workload as c

PLAN = json.loads((ROOT / "examples/workload-reference-candidate.json").read_text())


def observations(plan, role):
    profile = plan[role]
    return dict(boot_id=("a" if role=="reference" else "b")*8+"-0000-0000-0000-000000000000",
                hip_inventory=dict(schema=1, runtime=profile["hip_runtime"], driver=profile["hip_driver"],
                                   devices=[dict(ordinal=i,bdf=bdf,arch="gfx1030")
                                            for i,bdf in enumerate(profile["gpus"])]),
                worker_sha256=profile["worker_sha256"], device_count=profile["tp"])


def records(plan):
    return [dict(prompt_sha256=e.digest_json(prompt), tokens=list(range(plan["max_tokens"])),
                 logprobs=[-0.5]*plan["max_tokens"]) for prompt in plan["prompts"]]


def capture(plan, role):
    with patch.dict(os.environ, {}, clear=True):
        env = c.offline_environment()
    return dict(schema=1, role=role, plan_sha256=e.digest_json(plan),
                profile=copy.deepcopy(plan[role]), versions=copy.deepcopy(plan["versions"]),
                model_sha256=plan["model_sha256"],
                runs=[records(plan) for _ in range(plan["repeats"])],
                runtime_environment={k:v for k,v in env.items() if k in c.common.ENV_KEYS or
                    k.startswith(("NCCL_","RCCL_","VLLM_","HF_","TRANSFORMERS_"))},
                capture_source_sha256="a"*64, **observations(plan,role))


class Workload(unittest.TestCase):
    def setUp(self):
        self.plan=copy.deepcopy(PLAN)
        self.ref=capture(self.plan,"reference")
        self.cand=capture(self.plan,"candidate")

    def test_example_and_complete_comparison(self):
        e.validate_plan(self.plan)
        result=e.compare(self.plan,self.ref,self.cand)
        self.assertEqual(result["status"],"MATCH")
        self.assertEqual(result["compared_tokens"],128)
        self.assertEqual(result["application"],"UNVERIFIED")
        self.assertEqual(result["routing"],"UNVERIFIED")

    def test_token_divergence(self):
        self.cand["runs"][1][0]["tokens"][-1]+=1
        with self.assertRaisesRegex(ValueError,"token divergence"):
            e.compare(self.plan,self.ref,self.cand)

    def test_logprob_tolerance(self):
        self.cand["runs"][1][0]["logprobs"][0]=-0.51
        self.assertAlmostEqual(e.compare(self.plan,self.ref,self.cand)["max_abs_logprob_delta"],0.01)
        self.cand["runs"][1][0]["logprobs"][0]=-0.53
        with self.assertRaisesRegex(ValueError,"logprob divergence"):
            e.compare(self.plan,self.ref,self.cand)

    def test_reference_repeats_must_agree(self):
        self.ref["runs"][1][0]["tokens"][-1]+=1
        with self.assertRaises(ValueError):
            e.compare(self.plan,self.ref,self.cand)

    def test_bad_numeric_evidence(self):
        for value in (float("nan"),float("inf"),True,0.1):
            invalid=copy.deepcopy(self.cand)
            invalid["runs"][0][0]["logprobs"][0]=value
            with self.subTest(value=value),self.assertRaises(ValueError):
                e.compare(self.plan,self.ref,invalid)

    def test_missing_prompt_repeat_or_token(self):
        for field in ("repeat","prompt","token"):
            invalid=copy.deepcopy(self.cand)
            if field=="repeat":
                invalid["runs"].pop()
            elif field=="prompt":
                invalid["runs"][0].pop()
            else:
                invalid["runs"][0][0]["tokens"].pop()
            with self.subTest(field=field),self.assertRaises(ValueError):
                e.compare(self.plan,self.ref,invalid)

    def test_approved_identity(self):
        for key,value in (("worker_sha256","f"*64),("device_count",1),("model_sha256","f"*64),
                          ("boot_id",self.ref["boot_id"]),("capture_source_sha256","f"*64)):
            with self.subTest(key=key),self.assertRaises(ValueError):
                e.compare(self.plan,self.ref,dict(self.cand,**{key:value}))
        invalid=copy.deepcopy(self.cand)
        invalid["hip_inventory"]["devices"][0]["arch"]="gfx90a"
        with self.assertRaises(ValueError):
            e.compare(self.plan,self.ref,invalid)
        invalid=copy.deepcopy(self.cand)
        invalid["hip_inventory"]["runtime"]+=1
        with self.assertRaises(ValueError):
            e.compare(self.plan,self.ref,invalid)

    def test_environment_drift(self):
        self.cand["runtime_environment"]["HSA_FORCE_FINE_GRAIN_PCIE"]="1"
        with self.assertRaisesRegex(ValueError,"runtime options differ"):
            e.compare(self.plan,self.ref,self.cand)

    def test_invalid_profiles(self):
        for field,value in (("tp",True),("release","7.0.0-4344-generic"),
                            ("gpus",{}),("hip_runtime",0)):
            invalid=copy.deepcopy(self.plan)
            invalid["candidate"][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                e.validate_plan(invalid)

    def test_offline_environment(self):
        with patch.dict(os.environ,{},clear=True):
            env=c.offline_environment()
            self.assertEqual(env["HF_HUB_OFFLINE"],"1")
            self.assertEqual(env["VLLM_WORKER_MULTIPROC_METHOD"],"spawn")
        for key in ("HF_ENDPOINT","VLLM_PLUGINS","NCCL_CONF_FILE","HIP_VISIBLE_DEVICES"):
            with patch.dict(os.environ,{key:"override"},clear=True),self.assertRaises(ValueError):
                c.offline_environment()

    def outputs(self):
        return [NS(prompt_token_ids=p,finished=True,outputs=[NS(
            token_ids=list(range(self.plan["max_tokens"])),
            logprobs=[{i:NS(logprob=-0.5)} for i in range(self.plan["max_tokens"])],
            finish_reason="length")]) for p in self.plan["prompts"]]

    def test_capture_supervisor_and_identity_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"plan.json"
            path.write_text(json.dumps(self.plan))
            observed=observations(self.plan,"candidate")
            def result(*args,**kwargs):
                return dict(versions=self.plan["versions"],records=records(self.plan))
            with patch.dict(os.environ,{},clear=True), patch.object(c,"model_manifest"), \
                 patch.object(c,"observe",return_value=observed), \
                 patch.object(c.common,"run_worker",side_effect=result):
                actual=c.capture(self.plan,path,"candidate",Path("worker"),Path("model"),Path("manifest"),30)
                self.assertEqual(actual["runs"],[records(self.plan)]*self.plan["repeats"])
                self.assertEqual(actual["hip_inventory"],observed["hip_inventory"])
            drift=dict(observed,boot_id=self.ref["boot_id"])
            with patch.dict(os.environ,{},clear=True), patch.object(c,"model_manifest"), \
                 patch.object(c,"observe",side_effect=[observed,drift]), \
                 patch.object(c.common,"run_worker") as worker:
                with self.assertRaisesRegex(ValueError,"identity drift"):
                    c.capture(self.plan,path,"candidate",Path("worker"),Path("model"),Path("manifest"),30)
                worker.assert_not_called()

    def test_vllm_api_contract_with_mocked_modules(self):
        p=self.plan["candidate"]
        cfg=NS(parallel_config=NS(tensor_parallel_size=p["tp"],disable_custom_all_reduce=True),
               model_config=NS(enforce_eager=True))
        engine=NS(llm_engine=NS(vllm_config=cfg),generate=lambda prompts,params,use_tqdm:self.outputs())
        from unittest.mock import Mock
        llm=Mock(return_value=engine)
        params=Mock(return_value="sampling")
        vllm=NS(__version__=self.plan["versions"]["vllm"],LLM=llm,SamplingParams=params)
        torch=NS(__version__=self.plan["versions"]["torch"],version=NS(hip=self.plan["versions"]["hip"]))
        inputs=NS(TokensPrompt=lambda **kw:kw)
        with patch.dict(sys.modules,{"vllm":vllm,"torch":torch,"vllm.inputs":inputs}):
            actual=c.child(self.plan,"candidate",Path("/approved/model"))
            self.assertEqual(actual["records"],records(self.plan))
            self.assertFalse(llm.call_args.kwargs["trust_remote_code"])
            self.assertEqual(llm.call_args.kwargs["load_format"],"safetensors")
            self.assertTrue(llm.call_args.kwargs["disable_custom_all_reduce"])
            self.assertEqual(params.call_args.kwargs["temperature"],0)
            cfg.parallel_config.tensor_parallel_size=1
            with self.assertRaisesRegex(ValueError,"engine configuration differs"):
                c.child(self.plan,"candidate",Path("/approved/model"))

    def test_extract_outputs(self):
        self.assertEqual(c.extract_outputs(self.outputs(),self.plan["prompts"],self.plan["max_tokens"]),
                         records(self.plan))

    def test_extract_rejects_incomplete_or_missing_logprob(self):
        for mode in ("short","missing","wrong-prompt","eos"):
            outputs=self.outputs()
            if mode=="short":
                outputs.pop()
            elif mode=="missing":
                outputs[0].outputs[0].logprobs[0]={}
            elif mode=="wrong-prompt":
                outputs[0].prompt_token_ids=[]
            else:
                outputs[0].outputs[0].finish_reason="stop"
            with self.subTest(mode=mode),self.assertRaises(ValueError):
                c.extract_outputs(outputs,self.plan["prompts"],self.plan["max_tokens"])


class Manifest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"model"
        self.root.mkdir()
        (self.root/"config.json").write_text("{}")
        (self.root/"model.safetensors").write_bytes(b"fixture only")
        self.path=Path(self.temp.name)/"manifest.json"
        self.manifest=dict(schema=1,files={p.name:c.common.digest(p) for p in self.root.iterdir()})
        self.path.write_text(json.dumps(self.manifest))
        self.sha=e.digest_json(self.manifest)

    def test_exact_manifest(self):
        self.assertEqual(c.model_manifest(self.path,self.root,self.sha),self.manifest)

    def test_modified_missing_extra(self):
        for mode in ("modified","missing","extra"):
            with self.subTest(mode=mode):
                model=self.root/"model.safetensors"
                model.write_bytes(b"fixture only")
                extra=self.root/"extra"
                if extra.exists(): extra.unlink()
                if mode=="modified": model.write_bytes(b"changed")
                elif mode=="missing": model.unlink()
                else: extra.write_text("extra")
                with self.assertRaises(ValueError):
                    c.model_manifest(self.path,self.root,self.sha)

    def test_symlink_refused(self):
        (self.root/"link").symlink_to(self.root/"model.safetensors")
        with self.assertRaises(ValueError):
            c.model_manifest(self.path,self.root,self.sha)

    def test_manifest_digest_and_traversal(self):
        with self.assertRaises(ValueError):
            c.model_manifest(self.path,self.root,"f"*64)
        self.manifest["files"]["../escape"]="f"*64
        self.path.write_text(json.dumps(self.manifest))
        with self.assertRaises(ValueError):
            c.model_manifest(self.path,self.root,e.digest_json(self.manifest))


if __name__=="__main__":
    unittest.main(verbosity=2)
