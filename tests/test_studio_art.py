import json
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from app.server import artwork
from app.server.visual import square_lattice, Layers


def test_checks_distinguish_overlay_and_clear_icon(monkeypatch):
    monkeypatch.setattr(artwork,"read_words",lambda im: [])
    data=np.zeros((128,128,4),dtype=np.uint8)
    data[10:118,10:118]=[210,155,39,255]
    report=artwork.inspect(Image.fromarray(data))
    assert not report["warnings"] and 20<report["alpha"]<40
    data[60:62,13:115]=[255,255,255,255]
    assert any("Streifen" in v for v in artwork.inspect(Image.fromarray(data))["warnings"])
    with pytest.raises(ValueError,match="leer"):
        artwork.inspect(Image.new("RGBA",(50,50)))


def test_codex_job_strict_output_and_no_key(monkeypatch,tmp_path):
    monkeypatch.setenv("CODEX_HOME",str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY","dummy")
    monkeypatch.setattr(artwork.shutil,"which",lambda cmd:"codex")
    monkeypatch.setattr(artwork,"read_words",lambda im: [])
    thread="01234567-1234-5678-abcd-123456789abc"
    event=json.dumps({"type":"thread.started","thread_id":thread})
    folder=tmp_path/"generated_images"/thread
    folder.mkdir(parents=True)
    def run(args,**options):
        assert "OPENAI_API_KEY" not in options["env"]
        if args[1]=="login":
            return SimpleNamespace(returncode=0,stdout="Logged in using ChatGPT",stderr="")
        assert "--image" not in args and "read-only" in args
        assert "Motivdaten" in options["input"]
        image=Image.new("RGBA",(60,60))
        image.paste("#cca022",(10,10,50,50))
        image.save(folder/"demo.png")
        return SimpleNamespace(returncode=0,stdout=event)
    monkeypatch.setattr(artwork.subprocess,"run",run)
    with pytest.raises(ValueError,match="bestätigen"):
        artwork.handle({"mode":"generate","prompt":"Symbol"})
    assert artwork.handle({"mode":"generate","prompt":"Symbol","confirm":True})["png"].startswith("iVBOR")
    with pytest.raises(ValueError):
        artwork.result_file(event,tmp_path/"generated_images",time.time()+100)
    with pytest.raises(ValueError):
        artwork.result_file(event.replace(thread,"../other"),tmp_path/"generated_images",0)


def test_no_codex_api_fallback(monkeypatch):
    monkeypatch.setattr(artwork.shutil,"which",lambda cmd:None)
    with pytest.raises(ValueError,match="Codex-CLI"):
        artwork.generate("Test",None)


def test_grid_requires_edges_and_rejects_gaps():
    image=np.zeros((360,480,3),dtype=np.uint8)
    for y in [70,168]:
        for x in [100,198,296]:
            image[y-40:y+40,x-40:x+40]=190
    layers=Layers(Image.fromarray(image),[])
    assert len(square_lattice(layers.edge))==6
    assert square_lattice(np.zeros_like(layers.edge))==[]
    assert all(b["kind"]=="panel" for b in layers.detect())


def test_no_objects_in_blank_image():
    assert Layers(Image.new("RGB",(800,400),"purple"),[]).detect()==[]
