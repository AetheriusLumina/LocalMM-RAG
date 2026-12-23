"""Run an invalid-input CLI with its optional parser explicitly unavailable."""
import runpy
import sys


class NoPdfParser:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'pypdf':
            raise ModuleNotFoundError('pypdf deliberately unavailable in boundary test')
        return None


sys.meta_path.insert(0, NoPdfParser())
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
