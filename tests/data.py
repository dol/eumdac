from urllib.parse import quote as url_quote
from datetime import datetime

import requests
import responses


CONSUMER_KEY = 'pewh0CiBQ5Gl8BX7K2i8vww9tsr0'
CONSUMER_SECRET = 'cP58wJbenKRPaK9RKA8ODPxHmkw1'
CREDENTIALS = (CONSUMER_KEY, CONSUMER_SECRET)
TOKEN_VALUE = "1f29ecb3-5973-35d5-a7e6-ec3348c9c49a"
TOKEN_EXPIRES_IN = 970
COLLECTION_LIST = ["EO:EUM:DAT:MSG:HRSEVIRI", "EO:EUM:DAT:MSG:MSG15-RSS"]
COLLECTION_GEOMETRY = {
    "type" : "Polygon",
    "coordinates" : [[[-79, 81], [-79, -81], [79, -81], [79, 81], [-79, 81]]]
}
COLLECTION_PROPERTIES = {
    "type": "Properties",
    "kind": "Dataset",
    "identifier": "EO:EUM:DAT:MSG:HRSEVIRI",
    "title": "High Rate SEVIRI Level 1.5 Image Data - MSG - 0\n              degree",
    "abstract": """Rectified (level 1.5) Meteosat SEVIRI image data. The data is
          transmitted as High Rate transmissions in 12 spectral channels. Level 1.5 image data
          corresponds to the geolocated and radiometrically pre-processed image data, ready for
          further processing, e.g. the extraction of meteorological products. Any spacecraft
          specific effects have been removed, and in particular, linearisation and equalisation of
          the image radiometry has been performed for all SEVIRI channels. The on-board blackbody
          data has been processed. Both radiometric and geometric quality control information is
          included. Images are made available with different timeliness according to their latency:
          quarter-hourly images if latency is more than 3 hours and hourly images if latency is less
          than 3 hours (for a total of 87 images per day). To enhance the perception for areas which
          are on the night side of the Earth a different mapping with increased contrast is applied
          for IR3.9 product. The greyscale mapping is based on the EBBT which allows to map the
          ranges 200 K to 300 K for the night and 250 K to 330 K for the day.""",
    "updated": "2020-02-27",
    "rights": [
        "NRTLicense - required for accessing the data less than 3 hours old",
        "GeneralLicense"
    ]
}
COLLECTION_ID = "EO:EUM:DAT:MSG:HRSEVIRI"
PRODUCT_ID = "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA"
PRODUCT_COLLECTION = COLLECTION_ID
PRODUCT_GEOMETRY = {}
PRODUCT_PROPERTIES = {
    "identifier": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
    "title": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
    "date": "2019-01-01T12:15:10.44Z/2019-01-01T12:27:43.644Z",
    "updated": "2019-01-01T12:15:10.44Z",
    "acquisitionInformation": [
        {
            "platform": {
                "platformShortName": "MSG4"
            },
            "instrument": {
                "instrumentShortName": "SEVIRI"
            }
        }
    ],
    "productInformation": {
        "size": 182118
    },
    "entries": [
        "EOPMetadata.xml",
        "manifest.xml",
        "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA.nat"
    ]
}
PRODUCT_MANIFEST = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<informationPackage xmlns="http://www.eumetsat.int/sip">
    <dataSection>
        <dataObject ID="MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA.nat">
            <fileType>Data</fileType>
            <format>Native</format>
            <size>271175723</size>
            <path>MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA.nat</path>
        </dataObject>
    </dataSection>
    <eopmetadataSection>
        <path>EOPMetadata.xml</path>
    </eopmetadataSection>
</informationPackage>"""
PRODUCT_METADATA = {
    "type": "Feature",
    "id": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
    "geometry": {
        "type": "Point",
        "coordinates": [
            0,
            0
        ]
    },
    "properties": {
        "identifier": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
        "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
        "title": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
        "date": "2019-01-01T12:15:10.440000000Z/2019-01-01T12:27:43.644000000Z",
        "updated": "2019-01-01T12:27:43.644000000Z",
        "status": "ACQUIRED",
        "links": {
            "type": "Links",
            "data": [
                {
                    "type": "Link",
                    "href": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA?type=sip",
                    "mediaType": "application/zip",
                    "title": "Product download"
                }
            ],
            "previews": [
                {
                    "type": "Link",
                    "href": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA?type=browse",
                    "mediaType": "image/jpeg",
                    "category": "Quicklook"
                }
            ]
        },
        "platform": {
            "platformShortName": "MSG4",
            "orbitType": "GEO"
        },
        "instrument": {
            "instrumentShortName": "SEVIRI",
            "operationalMode": "FSS"
        },
        "operationalMode": "FSS",
        "productInformation": {
            "productType": "MSG15",
            "size": 264824,
            "version": "1",
            "timeliness": "NOMINAL",
            "qualityInformation": {
                "qualityStatus": "NOMINAL"
            },
            "processingInformation": {
                "processingCenter": "EUM",
                "processingDate": "2019-01-01T12:28:01Z",
                "processorName": "IDPF-I",
                "processorVersion": "NA",
                "nativeProductFormat": "MSGNative",
                "processingMode": "N"
            },
            "histograms": [
                {
                    "bandId": "[eop:bandId]"
                }
            ],
            "granuleType": "DP",
            "processingLevel": "15",
            "missingData": 0
        },
        "acquisitionInformation": [
            {
                "platform": {
                    "platformShortName": "MSG4",
                    "orbitType": "GEO"
                },
                "instrument": {
                    "instrumentShortName": "SEVIRI",
                    "operationalMode": "FSS"
                },
                "operationalMode": "FSS",
                "acquisitionParameters": {
                    "acquisitionType": "NOMINAL",
                    "acquisitionSubType": "O",
                    "acquisitionStation": "PGS",
                    "acquisitionDate": "2019-01-01T12:27:43.644000000Z"
                }
            }
        ]
    }
}
SEARCH_START = datetime(2021, 1, 1, 0, 0, 0)
SEARCH_END = datetime(2021, 1, 1, 1, 0, 0)
SEARCH_PRODUCTS = [
    'MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA',
    'MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA',
    'MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA',
    'MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA'
]

mocked_responses = [
    {
        "request": {
            "method": "POST",
            "url": "https://api.eumetsat.int/token",
            "auth": requests.auth.HTTPBasicAuth(*CREDENTIALS),
            "data": {"grant_type": "client_credentials"}
        },
        "response": {
            "status": 200,
            "headers": {
                "Content-Encoding": "gzip"
            },
            "json": {
                "access_token": TOKEN_VALUE,
                "scope": "am_application_scope default",
                "token_type": "Bearer",
                "expires_in": TOKEN_EXPIRES_IN
            }
        }
    },
    {
        "request": {
            "method": "GET",
            "url": "https://api.eumetsat.int/data/browse/collections",
            "params": {"format": "json"},
        },
        "response": {
            "status": 200,
            "headers": {
                "Content-Encoding": "gzip"
            },
            "json": {
                "links": [
                    {"title": collection}
                    for collection in COLLECTION_LIST
                ]
            }
        }
    },
    {
        "request": {
            "method": "GET",
            "url": f"https://api.eumetsat.int/data/browse/collections/{url_quote(COLLECTION_ID)}",
            "headers": {},
            "params": {"format": "json"},
        },
        "response": {
            "status": 200,
            "headers": {
                "Content-Type": "application/json",
                "Content-Encoding": "gzip"
            },
            "json": {
                "collection": {
                    "type": "Feature",
                    "id": "EO:EUM:DAT:MSG:HRSEVIRI",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [
                                    -79,
                                    81
                                ],
                                [
                                    -79,
                                    -81
                                ],
                                [
                                    79,
                                    -81
                                ],
                                [
                                    79,
                                    81
                                ],
                                [
                                    -79,
                                    81
                                ]
                            ]
                        ]
                    },
                    "properties": {
                        "type": "Properties",
                        "kind": "Dataset",
                        "identifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                        "title": "High Rate SEVIRI Level 1.5 Image Data - MSG - 0\n              degree",
                        "abstract": """Rectified (level 1.5) Meteosat SEVIRI image data. The data is
          transmitted as High Rate transmissions in 12 spectral channels. Level 1.5 image data
          corresponds to the geolocated and radiometrically pre-processed image data, ready for
          further processing, e.g. the extraction of meteorological products. Any spacecraft
          specific effects have been removed, and in particular, linearisation and equalisation of
          the image radiometry has been performed for all SEVIRI channels. The on-board blackbody
          data has been processed. Both radiometric and geometric quality control information is
          included. Images are made available with different timeliness according to their latency:
          quarter-hourly images if latency is more than 3 hours and hourly images if latency is less
          than 3 hours (for a total of 87 images per day). To enhance the perception for areas which
          are on the night side of the Earth a different mapping with increased contrast is applied
          for IR3.9 product. The greyscale mapping is based on the EBBT which allows to map the
          ranges 200 K to 300 K for the night and 250 K to 330 K for the day.""",
                        "date": "2004-01-19/",
                        "updated": "2020-02-27",
                        "rights": [
                            "NRTLicense - required for accessing the data less than 3 hours old",
                            "GeneralLicense"
                        ],
                        "links": []
                    }
                },
                "links": []
            }
        }
    },
    {
        "request": {
            "method": "GET",
            "url": f"https://api.eumetsat.int/data/browse/products/{url_quote(PRODUCT_ID)}",
            "params": {"format": "json"},
        },
        "response": {
            "status": 200,
            "headers": {
                "Content-Encoding": "gzip"
            },
            "json": {
                "type": "Feature",
                "id": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
                "geometry": {},
                "properties": {
                    "identifier": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
                    "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                    "title": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA",
                    "date": "2019-01-01T12:15:10.44Z/2019-01-01T12:27:43.644Z",
                    "updated": "2019-01-01T12:15:10.44Z",
                    "acquisitionInformation": [
                        {
                            "platform": {
                                "platformShortName": "MSG4"
                            },
                            "instrument": {
                                "instrumentShortName": "SEVIRI"
                            }
                        }
                    ],
                    "productInformation": {
                        "size": 182118
                    },
                    "links": {
                        "sip-entries": [
                            {"title": "EOPMetadata.xml"},
                            {"title": "manifest.xml"},
                            {"title": "MSG4-SEVI-MSG15-0100-NA-20190101122743.644000000Z-NA.nat"}
                        ]
                    }
                }
            }
        }
    },
    {
        "request": {
            "method": "GET",
            "url": f"https://api.eumetsat.int/data/download/products/{url_quote(PRODUCT_ID)}/metadata",
            "params": {"format": "json"}
        },
        "response": {
            "status": 200,
            "headers": {
                "Content-Encoding": "gzip"
            },
            "json": PRODUCT_METADATA
        }
    },
    {
        "request": {
            "method": "GET",
            "url": f"https://api.eumetsat.int/data/download/products/{url_quote(PRODUCT_ID)}/entry",
            "params": {"name": "manifest.xml"},
            "headers": {"authorization": f"Bearer {TOKEN_VALUE}"}
        },
        "response": {
            "status": 200,
            "headers": {
                'Transfer-Encoding': 'chunked',
                'Content-Type': 'application/xml',
                'Content-Disposition': 'attachment; filename="manifest.xml"',
                'Content-Encoding': 'gzip'
            },
            "body": PRODUCT_MANIFEST,
            "stream": True
        }
    },
    {
        "request": {
            "method": "GET",
            "url": "https://api.eumetsat.int/data/search-products/os",
            "params": {
                'format': 'json',
                'pi': 'EO:EUM:DAT:MSG:HRSEVIRI',
                'dtstart': '2021-01-01T00:00:00',
                'dtend': '2021-01-01T01:00:00',
                'c': 100,
                'si': 0
            }
        },
        "response": {
            "status": 200,
            "json": {
                "id": "https://api.eumetsat.int/data/search-products/os?pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2021-01-01T00:00:00&dtend=2021-01-01T01:00:00&si=0&c=100&",
                "type": "FeatureCollection",
                "properties": {
                    "type": "Properties",
                    "title": "EUMETSAT OLDA EOP OpenSearch (EOPOS) results feed for EO:EUM:DAT:MSG:HRSEVIRI",
                    "subTitle": "Search results for your query pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2021-01-01T00:00:00&dtend=2021-01-01T01:00:00&si=0&c=100&",
                    "rights": "Copyright",
                    "updated": "2021-07-30T10:51:31.839Z",
                    "subject": "climatologyMeteorologyAtmosphere",
                    "totalResults": 4,
                    "itemsPerPage": 100,
                    "startIndex": 0,
                    "parameters": [
                        {
                            "name": "sat",
                            "value": "platformShortName",
                            "title": "Mission / Satellite",
                            "minimum": 0,
                            "options": [
                                {
                                    "value": "MSG4",
                                    "results": 4
                                }
                            ]
                        },
                        {
                            "name": "dtstart",
                            "value": "start",
                            "title": "Temporal Start",
                            "minimum": 0,
                            "minInclusive": "2021-01-01T00:00:10.382Z",
                            "maxInclusive": "2021-01-01T00:45:11.056Z"
                        },
                        {
                            "name": "dtend",
                            "value": "end",
                            "title": "Temporal End",
                            "minimum": 0,
                            "minInclusive": "2021-01-01T00:12:42.979Z",
                            "maxInclusive": "2021-01-01T00:57:43.653Z"
                        }
                    ],
                    "links": {
                        "search": {
                            "type": "application/opensearchdescription+xml",
                            "href": "https://api.eumetsat.int/data/search-products/os?",
                            "title": "OpenSearch Description Document"
                        },
                        "self": {
                            "type": "application/json",
                            "href": "https://api.eumetsat.int/data/search-products/os?pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2021-01-01T00:00:00&dtend=2021-01-01T01:00:00&si=0&c=100&format=json",
                            "title": "this search"
                        },
                        "first": {
                            "type": "application/json",
                            "href": "https://api.eumetsat.int/data/search-products/os?pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2021-01-01T00:00:00&dtend=2021-01-01T01:00:00&c=100&format=json",
                            "title": "first result page"
                        },
                        "last": {
                            "type": "application/json",
                            "href": "https://api.eumetsat.int/data/search-products/os?pi=EO:EUM:DAT:MSG:HRSEVIRI&dtstart=2021-01-01T00:00:00&dtend=2021-01-01T01:00:00&si=0&c=100&format=json",
                            "title": "last result page"
                        }
                    }
                },
                "features": [
                    {
                        "type": "Feature",
                        "id": "MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA",
                        "geometry": {},
                        "properties": {
                            "identifier": "MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA",
                            "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                            "title": "MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA",
                            "date": "2021-01-01T00:45:11.056Z/2021-01-01T00:57:43.653Z",
                            "updated": "2021-01-01T00:45:11.056Z",
                            "acquisitionInformation": [
                                {
                                    "platform": {
                                        "platformShortName": "MSG4"
                                    },
                                    "instrument": {
                                        "instrumentShortName": "SEVIRI"
                                    }
                                }
                            ],
                            "productInformation": {
                                "productType": "MSG15",
                                "size": 119458,
                                "timeliness": "NOMINAL"
                            },
                            "links": {
                                "type": "Links",
                                "data": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA",
                                        "mediaType": "application/zip",
                                        "title": "Product download"
                                    }
                                ],
                                "alternates": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/metadata",
                                        "mediaType": "application/xml",
                                        "title": "Metadata"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/metadata?format=json",
                                        "mediaType": "application/json",
                                        "title": "Metadata in JSON format"
                                    }
                                ],
                                "previews": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/browse",
                                        "mediaType": "image/jpeg",
                                        "title": "Quicklook"
                                    }
                                ],
                                "sip-entries": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/entry?name=manifest.xml",
                                        "mediaType": "application/xml",
                                        "title": "manifest.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/entry?name=MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA.nat",
                                        "mediaType": "application/octet-stream",
                                        "title": "MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA.nat"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101005743.653000000Z-NA/entry?name=EOPMetadata.xml",
                                        "mediaType": "application/xml",
                                        "title": "EOPMetadata.xml"
                                    }
                                ]
                            }
                        }
                    },
                    {
                        "type": "Feature",
                        "id": "MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA",
                        "geometry": {},
                        "properties": {
                            "identifier": "MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA",
                            "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                            "title": "MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA",
                            "date": "2021-01-01T00:30:10.831Z/2021-01-01T00:42:43.429Z",
                            "updated": "2021-01-01T00:30:10.831Z",
                            "acquisitionInformation": [
                                {
                                    "platform": {
                                        "platformShortName": "MSG4"
                                    },
                                    "instrument": {
                                        "instrumentShortName": "SEVIRI"
                                    }
                                }
                            ],
                            "productInformation": {
                                "productType": "MSG15",
                                "size": 119401,
                                "timeliness": "NOMINAL"
                            },
                            "links": {
                                "type": "Links",
                                "data": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA",
                                        "mediaType": "application/zip",
                                        "title": "Product download"
                                    }
                                ],
                                "alternates": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/metadata",
                                        "mediaType": "application/xml",
                                        "title": "Metadata"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/metadata?format=json",
                                        "mediaType": "application/json",
                                        "title": "Metadata in JSON format"
                                    }
                                ],
                                "previews": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/browse",
                                        "mediaType": "image/jpeg",
                                        "title": "Quicklook"
                                    }
                                ],
                                "sip-entries": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/entry?name=manifest.xml",
                                        "mediaType": "application/xml",
                                        "title": "manifest.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/entry?name=EOPMetadata.xml",
                                        "mediaType": "application/xml",
                                        "title": "EOPMetadata.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA/entry?name=MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA.nat",
                                        "mediaType": "application/octet-stream",
                                        "title": "MSG4-SEVI-MSG15-0100-NA-20210101004243.429000000Z-NA.nat"
                                    }
                                ]
                            }
                        }
                    },
                    {
                        "type": "Feature",
                        "id": "MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA",
                        "geometry": {},
                        "properties": {
                            "identifier": "MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA",
                            "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                            "title": "MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA",
                            "date": "2021-01-01T00:15:10.606Z/2021-01-01T00:27:43.204Z",
                            "updated": "2021-01-01T00:15:10.606Z",
                            "acquisitionInformation": [
                                {
                                    "platform": {
                                        "platformShortName": "MSG4"
                                    },
                                    "instrument": {
                                        "instrumentShortName": "SEVIRI"
                                    }
                                }
                            ],
                            "productInformation": {
                                "productType": "MSG15",
                                "size": 119531,
                                "timeliness": "NOMINAL"
                            },
                            "links": {
                                "type": "Links",
                                "data": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA",
                                        "mediaType": "application/zip",
                                        "title": "Product download"
                                    }
                                ],
                                "alternates": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/metadata",
                                        "mediaType": "application/xml",
                                        "title": "Metadata"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/metadata?format=json",
                                        "mediaType": "application/json",
                                        "title": "Metadata in JSON format"
                                    }
                                ],
                                "previews": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/browse",
                                        "mediaType": "image/jpeg",
                                        "title": "Quicklook"
                                    }
                                ],
                                "sip-entries": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/entry?name=EOPMetadata.xml",
                                        "mediaType": "application/xml",
                                        "title": "EOPMetadata.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/entry?name=MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA.nat",
                                        "mediaType": "application/octet-stream",
                                        "title": "MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA.nat"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101002743.204000000Z-NA/entry?name=manifest.xml",
                                        "mediaType": "application/xml",
                                        "title": "manifest.xml"
                                    }
                                ]
                            }
                        }
                    },
                    {
                        "type": "Feature",
                        "id": "MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA",
                        "geometry": {},
                        "properties": {
                            "identifier": "MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA",
                            "parentIdentifier": "EO:EUM:DAT:MSG:HRSEVIRI",
                            "title": "MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA",
                            "date": "2021-01-01T00:00:10.382Z/2021-01-01T00:12:42.979Z",
                            "updated": "2021-01-01T00:00:10.382Z",
                            "acquisitionInformation": [
                                {
                                    "platform": {
                                        "platformShortName": "MSG4"
                                    },
                                    "instrument": {
                                        "instrumentShortName": "SEVIRI"
                                    }
                                }
                            ],
                            "productInformation": {
                                "productType": "MSG15",
                                "size": 119453,
                                "timeliness": "NOMINAL"
                            },
                            "links": {
                                "type": "Links",
                                "data": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA",
                                        "mediaType": "application/zip",
                                        "title": "Product download"
                                    }
                                ],
                                "alternates": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/metadata",
                                        "mediaType": "application/xml",
                                        "title": "Metadata"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/metadata?format=json",
                                        "mediaType": "application/json",
                                        "title": "Metadata in JSON format"
                                    }
                                ],
                                "previews": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/browse",
                                        "mediaType": "image/jpeg",
                                        "title": "Quicklook"
                                    }
                                ],
                                "sip-entries": [
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/entry?name=EOPMetadata.xml",
                                        "mediaType": "application/xml",
                                        "title": "EOPMetadata.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/entry?name=manifest.xml",
                                        "mediaType": "application/xml",
                                        "title": "manifest.xml"
                                    },
                                    {
                                        "type": "Link",
                                        "href": "https://api.eumetsat.int/data/download/products/MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA/entry?name=MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA.nat",
                                        "mediaType": "application/octet-stream",
                                        "title": "MSG4-SEVI-MSG15-0100-NA-20210101001242.979000000Z-NA.nat"
                                    }
                                ]
                            }
                        }
                    }
                ]
            }
        }
    }
]
