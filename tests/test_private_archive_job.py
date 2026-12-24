import unittest
from unittest.mock import patch
from scripts.private_archive_job import private_repo

class PrivateDestination(unittest.TestCase):
    def test_public_refused(self):
        with self.assertRaises(ValueError):
            private_repo('u/r',{'private':False,'visibility':'public','full_name':'u/r'})
    def test_same_repo_refused(self):
        with patch.dict('os.environ',{'GITHUB_REPOSITORY':'u/r'}):
            with self.assertRaises(ValueError):
                private_repo('u/r',{'private':True,'visibility':'private','full_name':'u/r'})
    def test_private_accepted(self):
        private_repo('u/r',{'private':True,'visibility':'private','full_name':'u/r'})
