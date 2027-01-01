import io
import unittest
from hashlib import sha256

from PIL import Image, PngImagePlugin
from pydantic import ValidationError

from style_cards import Card, pack, portable, unpack, is_card, match_dependencies
from test_agent_setup import fixture
from preferences import read_widgets


class CardCodecTests(unittest.TestCase):
    def setUp(self):
        out = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("workflow", "PRIVATE_GRAPH")
        Image.new("RGB",(40,50),"orange").save(out,"PNG",pnginfo=info)
        self.original = out.getvalue()
        self.template, self.nodes = fixture("moss")
        settings = read_widgets(self.template)
        settings.update(loras=[dict(lora_name="private/ink.safetensors",strength_model=-0.2)],
                        pixel_decoder=dict(pid_name="private/flux2_fullpid_anime2x.safetensors"))
        self.card = Card(name="橙色",version=1,workspace="moss",source_digest=sha256(self.original).hexdigest(),
                         recipe=dict(strength=0.8,workflow_settings=settings))
        portable(self.card.recipe)

    def test_portable_no_metadata_and_path_restore(self):
        data = pack(self.card,self.original)
        self.assertTrue(is_card(data))
        self.assertNotIn(b"PRIVATE_GRAPH",data)
        self.assertNotIn(b"private/",data)
        self.assertNotIn(b'"seed"',data)
        self.assertNotIn(b'"positive"',data)
        card, ref, thumb = unpack(data)
        self.assertEqual(self.card,card)
        self.assertFalse(is_card(ref))
        self.assertEqual(Image.open(io.BytesIO(ref)).getpixel((0,0)),(255,165,0))
        self.assertEqual(Image.open(io.BytesIO(thumb)).format,"JPEG")
        self.nodes["Flux2PixelDecoderLoader"] = {"input":{"required":{
            "pid_name":[["models/flux2_fullpid_anime2x.safetensors"]],"precision":[["fp16"]]}}}
        self.nodes["Flux2PixelDecoderDecode"] = {"input":{}}
        self.nodes["LoraLoader"] = {"input":{"required":{"lora_name":[["a/ink.safetensors"]]}}}
        self.assertEqual(match_dependencies(card,self.template,self.nodes),[])
        settings = card.recipe.workflow_settings
        self.assertEqual(settings.loras[0].lora_name,"a/ink.safetensors")
        self.assertEqual(settings.pixel_decoder.pid_name,"models/flux2_fullpid_anime2x.safetensors")
        self.assertEqual(settings.unet_name,read_widgets(self.template)["unet_name"])

    def test_invalid_or_stripped_cards(self):
        data = pack(self.card,self.original)
        for invalid in [self.original, data[:-22],data[:55],data[:33]+b"\xff"*4+data[37:],
                        data[:88]+bytes([data[88]^1])+data[89:]]:
            with self.assertRaises(ValueError):
                unpack(invalid)
        for extra in [{"version":2},{"workspace":"anima"},{"path":"../bad"},{"workflow":{}},
                      {"recipe":dict(self.card.recipe.model_dump(),character_id=4)}]:
            with self.assertRaises(ValidationError):
                Card.model_validate(self.card.model_dump() | extra)
