import hashlib
import sqlite3
import unittest
from unittest.mock import MagicMock, patch
import profiles
import ru
from contextlib import closing
from xml.etree import ElementTree as ET

from profiles import ROOT, REFS, draw
from profile_model import Model, MODELS, draw_model


class ProfileLibrary(unittest.TestCase):
    def test_changed_title_requires_revision(self):
        with closing(sqlite3.connect(':memory:')) as db:
            with closing(sqlite3.connect((ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro',uri=True)) as source:
                source.backup(db)
            root=MagicMock()
            root.__truediv__.return_value.read_text.return_value='<svg/>'
            profiles.build(db,root)
            with patch.dict(ru.PROFILES,{'7V1':('Другой заголовок',ru.PROFILES['7V1'][1])}):
                with self.assertRaisesRegex(ValueError,'новую редакцию профиля 7V1'):
                    profiles.build(db,root)

    def test_reference_set(self):
        with closing(sqlite3.connect((ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
            ranked=db.execute("select label,gs from profile_coverage where label<>'Special' order by gs desc,label limit 15").fetchall()
            self.assertEqual(list(REFS),[k for k,n in ranked])
            self.assertEqual(sum(n for k,n in ranked),2063)
            self.assertEqual(db.execute("select count(*),sum(gs),sum(total) from active_profile").fetchone(),(15,2063,8373))
            self.assertEqual(db.execute("select gs from profile_backlog where label='Special'").fetchone(),(78,))
            for label,*params in db.execute("select label,base,backing,dust,springs,external_steel from active_profile"):
                self.assertEqual(MODELS[label],Model(*params))
                self.assertEqual(label,Model(*params).label)
            for code,rev,asset,digest in db.execute("select label,rev,asset,sha256 from profile_reference"):
                data=(ROOT/'reports'/asset).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
                self.assertEqual(data,draw(code,rev).encode())
                self.assertTrue(ET.fromstring(data).tag.endswith('svg'))
            self.assertFalse(db.execute('pragma foreign_key_check').fetchall())

    def test_parameters(self):
        self.assertEqual(Model('7','V1',True,1).label,'7V1PM')
        self.assertEqual(Model('0',springs=2).label,'0M2')
        self.assertIsNone(MODELS['0'].springs)
        with self.assertRaises(ValueError):
            Model('0','V1')
        with self.assertRaises(ValueError):
            draw_model(Model('7','V1',True,2),1)
        with self.assertRaises(ValueError):
            draw_model(MODELS['6V2'],1,bore=35,outer=35)
        a=draw_model(MODELS['1PMA'],1,bore=24,outer=43,height=8.5)
        b=draw_model(MODELS['1PMA'],1,bore=25,outer=43,height=8.5)
        self.assertNotEqual(a,b)
