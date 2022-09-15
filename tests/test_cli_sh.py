import os
import re

import pytest

from tempfile import TemporaryDirectory
from sh import eumdac


@pytest.fixture
def tempdir_fixture():
    with TemporaryDirectory() as tempdir:
        olddir = os.getcwd()
        os.chdir(tempdir)
        yield tempdir
        os.chdir(olddir)


def assert_eumdac_output(args, regex):
    output = eumdac(*args, _truncate_exc=False, _tty_out=False)

    mat = re.search(regex, str(output))

    print(output)
    assert mat, (
        f"Output of \neumdac {' '.join(args)}\n"
        "did not match.\n"
        "---\n"
        f"The regex was '{regex}'\n"
        "---\n"
        "The output was:\n"
        "---\n"
        f"{output}"
        "---\n"
    )


def test_download_product(tempdir_fixture):
    args = "download -c MockCollection -p MockProduct --test".split()
    regex = r"Output directory: (.*)\r?\nDownloading .*"
    assert_eumdac_output(args, regex)


def test_skip_download_product(tempdir_fixture):
    args = "download -c MockCollection -p MockProduct --test".split()
    regex = r"Output directory: (.*(\r)?\n)+Skip .* it already exists"

    # First run to ensure the file exists already
    eumdac(*args, _truncate_exc=False, _tty_out=False)
    assert_eumdac_output(args, regex)


def test_download_product_entry(tempdir_fixture):
    args = "download -c MockCollection -p MockProduct --entry *.nc --test".split()
    regex = r"Output directory: (.*(\r)?\n)+Downloading .*"
    assert_eumdac_output(args, regex)


def test_download_time_range(tempdir_fixture):
    args = "download -c MockCollection --time-range 2020-03-01 2020-03-01T12:15 --test".split()
    # assert to download two items, beacause the FakeCollections search
    # will return 2 Products
    regex = r"(Output directory: (.*)\r?\nDownloading .*\r?\n){2}"
    assert_eumdac_output(args, regex)


def test_download_output_dir(tempdir_fixture):
    args = "download -c MockCollection --time-range 2020-03-01 2020-03-01T12:15 --output-dir outdir --test".split()

    regex = r"(Output directory: (.*/outdir)\r?\nDownloading .*\r?\n){2}"
    assert_eumdac_output(args, regex)
