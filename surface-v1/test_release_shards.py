import unittest
from release_shards import release_tag,validate_shards,country_cap
class Shards(unittest.TestCase):
 def rows(self,c,n):
    return [{'file':f'packet-{i:04d}','releaseTag':release_tag(c,i)} for i in range(n)]
 def test_existing_small_country_tags_unchanged(self):
    for c,n in [('AT',245),('EE',294),('LV',270),('BA',211),('LU',15)]:
        self.assertEqual(validate_shards(c,self.rows(c,n)),{release_tag(c,0):n})
    with self.assertRaises(ValueError):release_tag('EE',300)
 def test_hr_exact_322_shards(self):
    e=self.rows('HR',322)
    self.assertEqual(list(validate_shards('HR',e).values()),[300,22])
    self.assertTrue(e[299]['releaseTag'].endswith('-01'));self.assertTrue(e[300]['releaseTag'].endswith('-02'))
 def test_maximum_reviewed_country(self):
    self.assertEqual(list(validate_shards('LT',self.rows('LT',900)).values()),[300,300,300])
    with self.assertRaises(ValueError):release_tag('LT',900)
    with self.assertRaises(ValueError):validate_shards('DE',[{'file':str(i),'releaseTag':'bad'} for i in range(301)])
 def test_reject_duplicate_and_wrong_tag(self):
    e=self.rows('HR',322);e[-1]['releaseTag']=e[0]['releaseTag']
    with self.assertRaises(ValueError):validate_shards('HR',e)
    e=self.rows('HR',322);e[-1]['file']=e[0]['file']
    with self.assertRaises(ValueError):validate_shards('HR',e)
