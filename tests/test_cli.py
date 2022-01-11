import io
import unittest
import re
import os
import datetime
import sys
from unittest.mock import patch, mock_open, MagicMock

import eumidas
from eumidas.cli import cli
from eumidas.collection import Collection
from eumidas.product import Product
from eumidas.subscription import Subscription


class CliExit(Exception):
    pass


class CliError(Exception):
    pass


class TestCommandLineInterface(unittest.TestCase):
    credentials = ("abc", "xyz")

    def setUp(self):
        super().setUp()
        self.patch_argv()
        self.cli = cli
        self.get_mock("argparse.ArgumentParser.exit", new=MagicMock(side_effect=CliExit))
        self.mock_error = self.get_mock(
            "argparse.ArgumentParser.error", new=MagicMock(side_effect=CliError)
        )
        self.mock_stdin = self.get_mock("eumidas.cli.sys.stdin", new_callable=mock_open())
        self.mock_stdin.isatty.return_value = False

    def patch_argv(self):
        patcher = patch.object(sys, "argv", ["eumidas"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def get_mock(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    @patch("eumidas.AccessToken")
    @patch("pathlib.Path.open", new_callable=mock_open)
    def test_set_credentials(self, mock_path_open, mock_AccessToken):
        consumer_key, consumer_secret = self.credentials
        command_line = ["--set-credentials", consumer_key, consumer_secret]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), r"Credentials are correct.")
        mock_path_open.return_value.__enter__().write.assert_called_once_with(
            f"{consumer_key},{consumer_secret}"
        )

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_describe_list_collections(
        self, mock_DataStore, mock_AccessToken, mock_load_credentials
    ):
        mock_load_credentials.return_value = self.credentials
        collection = MagicMock(spec=Collection)
        collection.__str__.return_value = "MockCollection"
        collection.title = "MockTitle"
        mock_DataStore.return_value.collections = [collection]
        command_line = ["describe"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), "MockCollection - MockTitle")
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    def test_print_help(self):
        regex = re.compile(f"usage: (.*{os.linesep})+Eumetsat Data Services Client", re.MULTILINE)
        command_line = ["--help"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

        # print help if no argument is given
        command_line = []
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

    def test_print_version(self):
        command_line = ["--version"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), re.escape(eumidas.__version__))

    def test_pipe_in(self):
        self.mock_stdin.read.return_value = "--version"
        with patch("eumidas.cli.sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli()
            self.assertRegex(mock_stdout.getvalue(), re.escape(eumidas.__version__))

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_describe_collection(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        collection = MagicMock(spec=Collection)
        collection.__str__.return_value = "MockCollection"
        collection.title = "MockTitle"
        collection.abstract = "MockAbstract"
        collection.metadata = {"properties": {"date": "2020/"}}
        mock_DataStore.return_value.get_collection.return_value = collection
        command_line = ["describe", "-c", "MockCollection"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            regex = re.compile(
                f"MockCollection.*MockTitle(.*{os.linesep})+Date:(.*{os.linesep})+MockAbstract",
                re.MULTILINE,
            )
            self.assertRegex(mock_stdout.getvalue(), regex)
        mock_DataStore.return_value.get_collection.assert_called_once_with("MockCollection")
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    @patch("eumidas.cli.load_credentials")
    def test_describe_product_without_collection(self, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        command_line = ["--debug", "describe", "-p", "MockProduct"]
        with self.assertRaisesRegex(ValueError, "Product ID requires a Collection ID!"):
            self.cli(command_line)

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_describe_product(self, mock_DataStore, mock_AccessToken, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.collection = "MockCollection"
        product.satellite = "MockSatellite"
        product.instrument = "MockInstrument"
        product.sensing_start = datetime.datetime(2020, 1, 1)
        product.sensing_end = datetime.datetime(2020, 1, 2)
        product.size = 123456
        mock_DataStore.return_value.get_product.return_value = product
        expected_lines = [
            "MockCollection - MockProduct",
            "Mission: MockSatellite",
            "Instrument: MockInstrument",
            "Sensing Start: 2020-01-01T00:00:00.000Z",
            "Sensing End: 2020-01-02T00:00:00.000Z",
            "Size: 123456 KB",
            "",
        ]
        expected_output = os.linesep.join(expected_lines)
        command_line = ["describe", "-c", "MockCollection", "-p", "MockProduct"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertEqual(mock_stdout.getvalue(), expected_output)
        mock_DataStore.return_value.get_product.assert_called_once_with(
            "MockCollection", "MockProduct"
        )
        mock_AccessToken.assert_called_once_with(self.credentials)
        mock_DataStore.assert_called_once_with(mock_AccessToken.return_value)

    @patch("eumidas.cli.pathlib.Path.read_text")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_load_credentials(self, mock_DataStore, mock_AccessToken, mock_read_text):
        mock_read_text.return_value = "CONSUMER_KEY,CONSUMER_SECRET"
        mock_DataStore.return_value.collections = []
        command_line = ["describe"]
        self.cli(command_line)
        mock_AccessToken.assert_called_once_with(("CONSUMER_KEY", "CONSUMER_SECRET"))

    @patch("eumidas.cli.pathlib.Path.read_text")
    def test_load_credentials_file_not_found(self, mock_read_text):
        mock_read_text.side_effect = FileNotFoundError
        command_line = ["describe"]
        with self.assertRaises(CliError):
            self.cli(command_line)
        self.mock_error.assert_called_once_with("No credentials found! Please set credentials!")

    @patch("eumidas.cli.pathlib.Path.read_text")
    @patch("eumidas.AccessToken")
    @patch("eumidas.DataStore")
    def test_load_credentials_corrupted_file(
        self, mock_DataStore, mock_AccessToken, mock_read_text
    ):
        mock_read_text.return_value = "corrupted!"
        mock_DataStore.return_value.collections = []
        command_line = ["describe"]
        with self.assertRaises(CliError):
            self.cli(command_line)
        self.mock_error.assert_called_once()

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_search(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_collection = MagicMock(spec=Collection)
        mock_collection.search.return_value = [
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301121500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301120000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301114500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301113000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301111500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301110000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301104500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301103000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301101500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301100000.000000000Z-NA",
        ]
        mock_DataStore.return_value.get_collection.return_value = mock_collection
        command_line = [
            "search",
            "-s",
            "2020-03-01",
            "-e",
            "2020-03-01T12:15",
            "-c",
            "EO:EUM:DAT:MSG:CLM",
            "--limit",
            "3",
        ]
        expected_lines = [
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301121500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301120000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301114500.000000000Z-NA",
            "",
        ]
        expected_output = os.linesep.join(expected_lines)
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertEqual(mock_stdout.getvalue(), expected_output)

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_search_bbox(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_collection = MagicMock(spec=Collection)
        mock_collection.search.return_value = [
            "MockProduct-a",
            "MockProduct-b",
            "MockProduct-c",
            "MockProduct-d",
        ]
        mock_DataStore.return_value.get_collection.return_value = mock_collection
        command_line = [
            "search",
            "-c",
            "MockCollection",
            "--bbox",
            "2.0",
            "10.0",
            "10.0",
            "52.0",
            "--limit",
            "3",
        ]
        self.cli(command_line)
        mock_collection.search.assert_called_with(bbox="2.0,10.0,10.0,52.0")

    @patch("eumidas.cli.load_credentials")
    def test_debug(self, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        command_line = ["download", "-c", "MockCollection"]
        with self.assertRaises(CliError):
            self.cli(command_line)
        command_line = ["--debug", "download", "-c", "MockCollection"]
        with self.assertRaisesRegex(ValueError, "Please provide either products or a time-range!"):
            self.cli(command_line)

    @patch("pathlib.Path.rename")
    @patch("pathlib.Path.open", new_callable=mock_open)
    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_download_product(
        self, mock_DataStore, mock_load_credentials, mock_path_open, mock_path_rename
    ):
        mock_load_credentials.return_value = self.credentials
        mock_stream = io.BytesIO(b"ProductBytes")
        mock_stream.name = "MockProduct.zip"
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.open.return_value.__enter__.return_value = mock_stream
        mock_DataStore.return_value.get_product.return_value = product
        command_line = ["download", "-c", "MockCollection", "-p", "MockProduct"]
        regex = re.compile(f"Output directory: (.*{os.linesep})+Downloading .*", re.MULTILINE)
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

    @patch("pathlib.Path.is_file")
    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_skip_download_product(self, mock_DataStore, mock_load_credentials, mock_path_is_file):
        mock_path_is_file.return_value = True
        mock_load_credentials.return_value = self.credentials
        mock_stream = io.BytesIO(b"ProductBytes")
        mock_stream.name = "MockProduct.zip"
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.open.return_value.__enter__.return_value = mock_stream
        mock_DataStore.return_value.get_product.return_value = product
        command_line = ["download", "-c", "MockCollection", "-p", "MockProduct"]
        regex = re.compile(
            f"Output directory: (.*{os.linesep})+Skip .* it already exists", re.MULTILINE
        )
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

    @patch("pathlib.Path.rename")
    @patch("pathlib.Path.open", new_callable=mock_open)
    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_download_product_entry(
        self, mock_DataStore, mock_load_credentials, mock_path_open, mock_path_rename
    ):
        mock_load_credentials.return_value = self.credentials
        mock_stream = io.BytesIO(b"ProductBytes")
        mock_stream.name = "MockProduct.zip"
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.open.return_value.__enter__.return_value = mock_stream
        product.entries = ["MockProductEntry.nc"]
        mock_DataStore.return_value.get_product.return_value = product
        command_line = [
            "download",
            "-c",
            "MockCollection",
            "-p",
            "MockProduct",
            "--file-pattern",
            "*.nc",
        ]
        regex = re.compile(f"Output directory: (.*{os.linesep})+Downloading .*", re.MULTILINE)
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

    @patch("pathlib.Path.rename")
    @patch("pathlib.Path.open", new_callable=mock_open)
    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_download_time_range(
        self, mock_DataStore, mock_load_credentials, mock_path_open, mock_path_rename
    ):
        mock_collection = MagicMock(spec=Collection)
        mock_collection.search.return_value = [
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301121500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301120000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301114500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301113000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301111500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301110000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301104500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301103000.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301101500.000000000Z-NA",
            "MSG4-SEVI-MSGCLMK-0100-0100-20200301100000.000000000Z-NA",
        ]
        mock_DataStore.return_value.get_collection.return_value = mock_collection
        mock_load_credentials.return_value = self.credentials
        mock_stream = io.BytesIO(b"ProductBytes")
        mock_stream.name = "MockProduct.zip"
        product = MagicMock(spec=Product)
        product.__str__.return_value = "MockProduct"
        product.open.return_value.__enter__.return_value = mock_stream
        mock_DataStore.return_value.get_product.return_value = product
        command_line = [
            "download",
            "-c",
            "EO:EUM:DAT:MSG:CLM",
            "--time-range",
            "2020-03-01",
            "2020-03-01T12:15",
        ]
        regex = re.compile(f"Output directory: (.*{os.linesep})+Downloading .*", re.MULTILINE)
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), regex)

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_subscribe_list(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_subscription = MagicMock(spec=Subscription)
        mock_subscription.__str__.return_value = "MockSubscription"
        mock_subscription.url = "https://example.com"
        mock_subscription.collection = "MockCollection"
        mock_subscription.area_of_interesst = None
        mock_subscription.status = "ACTIVE"
        mock_DataStore.return_value.subscriptions = [mock_subscription]
        command_line = ["subscribe", "--list"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), r"Subscription ID: .*")

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_subscribe_list_empty(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_DataStore.return_value.subscriptions = []
        command_line = ["subscribe", "--list"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), r"no subscriptions registerred")

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_subscribe_delete(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_subscription = MagicMock(spec=Subscription)
        mock_DataStore.return_value.get_subscription.return_value = mock_subscription
        command_line = ["subscribe", "--delete", "0123456789"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            with self.assertRaises(CliExit):
                self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), r"deleted subscription 0123456789")
        mock_subscription.delete.assert_called_once()

    @patch("eumidas.cli.load_credentials")
    @patch("eumidas.DataStore")
    def test_subscribe(self, mock_DataStore, mock_load_credentials):
        mock_load_credentials.return_value = self.credentials
        mock_subscription = MagicMock(spec=Subscription)
        mock_subscription.__str__.return_value = "MockSubscription"
        mock_subscription.url = "https://example.com"
        mock_subscription.collection = "MockCollection"
        mock_subscription.area_of_interesst = None
        mock_subscription.status = "ACTIVE"
        mock_DataStore.return_value.new_subscription.return_value = mock_subscription
        command_line = ["subscribe", "-c", "MockCollection", "-u", "https://example.com"]
        with patch("sys.stdout", new_callable=io.StringIO) as mock_stdout:
            self.cli(command_line)
            self.assertRegex(mock_stdout.getvalue(), r"Subscription ID: .*")
        mock_DataStore.return_value.new_subscription.assert_called_once()
