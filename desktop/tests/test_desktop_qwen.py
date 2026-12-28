import pytest

from app.models.llama_cpp_server_client import LlamaCppServerClient
from app.models.llama_vision import MODEL_NAME, PROJECTOR_NAME


def test_bundled_text_cache_and_optional_vision(tmp_path,monkeypatch):
    server=tmp_path/'llama-server'
    binary=tmp_path/'usr/bin/llama-server'
    binary.parent.mkdir(parents=True)
    binary.touch()
    model=tmp_path/MODEL_NAME
    model.touch()
    (tmp_path/PROJECTOR_NAME).touch()
    runner=LlamaCppServerClient(server_exe=server,model_path=model,n_ctx=16384)
    args=runner.build_args()
    assert '--no-mmproj' in args and '--mmproj' not in args
    assert args[args.index("--sleep-idle-seconds")+1]=="300"
    for flag in ('--cache-type-k','--cache-type-v'):
        assert args[args.index(flag)+1]=='q8_0'
    stops=[]
    monkeypatch.setattr(runner,'stop',lambda:stops.append(1))
    monkeypatch.setattr(runner,'is_alive',lambda:True)
    runner._available=True
    runner.prepare_turn(False)
    assert not stops
    runner.prepare_turn(True)
    runner.prepare_turn(True)
    assert stops==[1]
    assert '--mmproj' in runner.build_args() and '--no-mmproj' not in runner.build_args()
    runner.prepare_turn(False)
    assert stops==[1,1] and '--no-mmproj' in runner.build_args()


@pytest.mark.parametrize('effort',['auto','light','medium','high','maximum'])
def test_same_gguf_for_every_effort(client,monkeypatch,effort):
    from app import main
    monkeypatch.setattr(main,'_current_backend',lambda:'llama-cpp-server')
    seen=[]
    async def chat(**kwargs):
        seen.append((kwargs['backend'],kwargs['model']))
        yield main.sse_event({'type':'done','content':'OK'})
    async def prepare(backend):
        assert backend=='llama-cpp-server'
    monkeypatch.setattr(main,'_prepare_local_models',prepare)
    monkeypatch.setattr(main.assistant_engine,'chat_stream',chat)
    r=client.post('/api/chat',json={'message':'Distingue ato e potência.','reasoning_level':effort,
                                   'model':'qwen2.5-coder:7b','auto_local_model':True})
    assert r.is_success and seen==[('llama-cpp-server',str(main.llama_cpp_server.model_path))]
    assert seen[0][1].endswith(MODEL_NAME)
