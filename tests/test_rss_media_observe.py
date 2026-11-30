import io
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image
import rss_media_observe as r

def jpeg(invert=False):
    im=Image.new("RGB",(640,360))
    im.putdata([((255 if invert else 0) ^ (x//3%256), y//2%256, (x+y)%256) for y in range(360) for x in range(640)])
    b=io.BytesIO();im.save(b,format="JPEG",quality=92);return b.getvalue()

class ObserveTests(unittest.TestCase):
    def test_missing_vk_service_key_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "VK_SERVICE_KEY not configured"):
            r.vk_posts("")

    def test_vk_requires_owned_photo_and_exact_site_link(self):
        good={"owner_id":r.GROUP,"id":17,"text":"https://iipike.ru/articles/test-story/?utm_source=vk",
              "attachments":[{"type":"photo","photo":{"owner_id":r.GROUP,"id":9,"sizes":[{"width":640,"height":360,"url":"https://sun1.userapi.com/p.jpg"}]}}]}
        self.assertIn("test-story",r.vk_observations([good]))
        self.assertEqual(r.vk_observations([dict(good,owner_id=1)]),{})
        self.assertEqual(r.vk_observations([dict(good,attachments=[{"type":"link","link":{"url":"https://iipike.ru/articles/test-story/"}}])]),{})
        self.assertEqual(r.vk_observations([dict(good,text="https://iipike.ru.evil.example/articles/test-story/")]),{})
    def test_dzen_needs_bound_url_and_stored_document_image(self):
        rows=[{"id":"story","site_first_dzen_id":"id","site_first_dzen_url":"https://dzen.ru/a/abcdefghijklmnop"}]
        item={"url":rows[0]["site_first_dzen_url"],"image":"https://avatars.dzeninfra.ru/get-zen_doc/123/abc/scale_1200"}
        self.assertIn("story",r.dzen_observations(rows,[item]))
        self.assertEqual(r.dzen_observations(rows,[dict(item,image="https://iipike.ru/image.jpg")]),{})
        self.assertEqual(r.dzen_observations(rows,[dict(item,image="https://avatars.dzeninfra.ru/get-zen_doc/abc?url=https://iipike.ru/a")]),{})
    def test_confirmation_requires_same_image_and_is_idempotent(self):
        local=jpeg();other=jpeg(True)
        self.assertTrue(r.matches_image(local,local))
        self.assertFalse(r.matches_image(local,other))
        with tempfile.TemporaryDirectory() as tmp:
            site=Path(tmp)
            (site/"assets/vk").mkdir(parents=True)
            (site/"assets/vk/test-story.jpg").write_bytes(local)
            (site/"news.json").write_text(json.dumps([{"id":"test-story","url":"articles/test-story/"}]))
            old={"schema_version":1,"items":[]}
            obs={"test-story":[("https://vk.com/wall-242308928_17","https://sun1.userapi.com/a.jpg")]}
            kwargs=dict(vk=obs,dzen={},now="2026-11-30T00:00:00Z")
            self.assertEqual(r.collect(site,old,fetch=lambda *_:other,**kwargs)[1],0)
            new,count=r.collect(site,old,fetch=lambda *_:local,**kwargs)
            self.assertEqual(count,1)
            self.assertEqual(r.collect(site,new,fetch=lambda *_:other,**kwargs),(new,0))
