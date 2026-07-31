from datetime import datetime

from eumdac.collection import Collection
from eumdac.datastore import DataStore
from eumdac.product import Product
from eumdac.token import OAuth2Token

from .base import DataServiceTestCase


class TestProduct(DataServiceTestCase):
    collection_id = "EO:EUM:DAT:MSG:HRSEVIRI"
    product_id = "MSG4-SEVI-MSG15-0100-NA-20221010104242.601000000Z-NA"
    product_manifest = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<informationPackage xmlns="http://www.eumetsat.int/sip">
    <dataSection>
        <dataObject ID="MSG4-SEVI-MSG15-0100-NA-20221010104242.601000000Z-NA.nat">
            <fileType>Data</fileType>
            <format>Native</format>
            <size>271175723</size>
            <path>MSG4-SEVI-MSG15-0100-NA-20221010104242.601000000Z-NA.nat</path>
        </dataObject>
    </dataSection>
    <eopmetadataSection>
        <path>EOPMetadata.xml</path>
    </eopmetadataSection>
</informationPackage>
"""

    def setUp(self):
        super().setUp()
        self.token = OAuth2Token(self.credentials_v2)
        self.datastore = DataStore(token=self.token)
        self.product = Product(self.collection_id, self.product_id, self.datastore)

    def test_string_representation(self):
        self.assertEqual(self.product_id, str(self.product))
        self.assertTrue(self.product_id in repr(self.product))

    def test_download_entry(self):
        with self.product.open("manifest.xml") as file:
            filename = file.name
            content = file.read()
        self.assertEqual(filename, "manifest.xml")
        self.assertEqual(content, self.product_manifest)

    def test_properties(self):
        collection = self.product.collection
        self.assertEqual(str(collection), self.collection_id)
        self.assertIsInstance(self.product.sensing_start, datetime)
        self.assertIsInstance(self.product.sensing_end, datetime)
        self.assertTrue(self.product.satellite.startswith("MSG"))
        self.assertEqual(self.product.instrument, "SEVIRI")
        self.assertIsInstance(self.product.size, int)
        self.assertIsInstance(self.product.metadata, dict)
        self.assertIn("properties", self.product.metadata)
        self.assertIn("manifest.xml", self.product.entries)
        self.assertIsInstance(self.product.acronym, str)
        self.assertIsInstance(self.product.product_type, str)
        self.assertEqual(self.product.product_type, self.product.acronym)
        self.assertEqual(self.product.timeliness, "NOMINAL")
        self.assertIsInstance(self.product.md5, str)
        self.assertIsInstance(self.product.processingTime, str)
        self.assertIsInstance(self.product.processorVersion, str)
        self.assertIsInstance(self.product.format, str)
        self.assertIsInstance(self.product.qualityStatus, str)
        self.assertIsInstance(self.product.ingested, datetime)
        self.assertIsInstance(self.product.orbit_type, str)
        self.assertIsInstance(self.product.orbit_is_LEO, bool)
        self.assertIsInstance(self.product.url, str)
        # These are none for GEO products
        self.assertIsNone(self.product.orbit_number)
        self.assertIsNone(self.product.orbit_direction)
        self.assertIsNone(self.product.relative_orbit)
        self.assertIsNone(self.product.cycle_number)

    def test_camparison(self):
        seviri_rss = Product(
            "EO:EUM:DAT:MSG:MSG15-RSS",
            "MSG2-SEVI-MSG15-0100-NA-20211013140918.098000000Z-NA",
            self.datastore,
        )
        avhrr_l1 = Product(
            "EO:EUM:DAT:METOP:AVHRRL1",
            "AVHR_xxx_1B_M01_20211014082503Z_20211014100403Z_N_O_20211014091048Z",
            self.datastore,
        )
        avhrr_l1_other = Product(
            "EO:EUM:DAT:METOP:AVHRRL1",
            "AVHR_xxx_1B_M01_20210206061303Z_20210206075503Z_N_O_20210206065931Z",
            self.datastore,
        )
        self.assertLess(avhrr_l1, seviri_rss)
        self.assertNotEqual(avhrr_l1, seviri_rss)
        self.assertLess(avhrr_l1_other, avhrr_l1)
        self.assertNotEqual(avhrr_l1_other, avhrr_l1)


class TestGetProductProperties(DataServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = OAuth2Token(self.credentials_v2)
        self.datastore = DataStore(token=self.token)
        self.products_setup_dict = self.products_setup()

    # Helpers

    @staticmethod
    def products_setup():
        products = [
            "MSG3-SEVI-MSG15-0100-NA-20240101101243.601000000Z-NA",
            "S3B_OL_2_WFR____20240303T120224_20240303T120321_20240305T045853_0056_090_194_4320_MAR_O_NT_003.SEN3",
            "W_XX-EUMETSAT-Darmstadt,IMG+SAT,MTI1+FCI-1C-RRAD-HRFI-FD--x-x---x_C_EUMT_20251010115303_IDPFI_OPE_20251010115006_20251010115923_N__O_0072_0000",
        ]

        collections = [
            "EO:EUM:DAT:MSG:HRSEVIRI",
            "EO:EUM:DAT:0407",
            "EO:EUM:DAT:0665",
        ]

        return {
            products[0]: [collections[0], "MSG", "SEVIRI", 1, "NOMINAL", None, None, None],
            products[1]: [collections[1], "Sentinel", "OLCI", 1, "NT", 1, "a", None],
            products[2]: [collections[2], "MTI1", "FCI", 1.0, "NRT", None, None, "a"],
        }

    def assert_product_properties(self, p_obj, p_setup):
        self.assertEqual(str(p_obj.collection), p_setup[0])
        self.assertIsInstance(p_obj.sensing_start, datetime)
        self.assertIsInstance(p_obj.sensing_end, datetime)
        self.assertTrue(p_obj.satellite.startswith(p_setup[1]))
        self.assertEqual(p_obj.instrument, p_setup[2])
        self.assertIsInstance(p_obj.size, type(p_setup[3]))
        self.assertIsInstance(p_obj.metadata, dict)
        self.assertIn("properties", p_obj.metadata)
        self.assertIn("manifest.xml", p_obj.entries)
        self.assertIsInstance(p_obj.acronym, str)
        self.assertEqual(p_obj.product_type, p_obj.acronym)
        self.assertEqual(p_obj.timeliness, p_setup[4])
        self.assertIsInstance(p_obj.md5, str)
        self.assertIsInstance(p_obj.processingTime, str)
        self.assertIsInstance(p_obj.processorVersion, str)
        self.assertIsInstance(p_obj.format, str)
        self.assertIsInstance(p_obj.qualityStatus, str)
        self.assertIsInstance(p_obj.ingested, datetime)
        self.assertIsInstance(p_obj.orbit_type, str)
        self.assertIsInstance(p_obj.orbit_is_LEO, bool)
        self.assertIsInstance(p_obj.url, str)
        # LEO specific
        self.assertIsInstance(p_obj.orbit_number, type(p_setup[5]))
        self.assertIsInstance(p_obj.relative_orbit, type(p_setup[5]))
        self.assertIsInstance(p_obj.cycle_number, type(p_setup[5]))
        self.assertIsInstance(p_obj.orbit_direction, type(p_setup[6]))
        # MTG specific
        self.assertIsInstance(p_obj.is_mtg, bool)
        self.assertIsInstance(p_obj.repeat_cycle, type(p_setup[7]))
        self.assertIsInstance(p_obj.region_coverage, type(p_setup[7]))
        self.assertIsInstance(p_obj.subregion_identifier, type(p_setup[7]))

    # Tests

    def test_get_product_directly_properties(self):
        for p_id, setup in self.products_setup_dict.items():
            print(f"Asserting: {p_id}")
            with self.subTest(product_id=p_id):
                p_obj = Product(setup[0], p_id, self.datastore)
                self.assert_product_properties(p_obj, setup)

    def test_get_product_search_properties(self):
        for p_id, setup in self.products_setup_dict.items():
            print(f"Asserting: {p_id}")
            with self.subTest(product_id=p_id):
                collection = Collection(setup[0], self.datastore)
                p_obj = collection.search(title=p_id).first()
                self.assert_product_properties(p_obj, setup)

    def test_get_product_opensearch_properties(self):
        for p_id, setup in self.products_setup_dict.items():
            print(f"Asserting: {p_id}")
            with self.subTest(product_id=p_id):
                p_obj = self.datastore.opensearch(f"pi={setup[0]}&title={p_id}").first()
                self.assert_product_properties(p_obj, setup)
