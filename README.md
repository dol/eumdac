# EUMDAC - EUMETSAT Data Access Client

**EUMDAC** is the **EUM**ETSAT **D**ata **A**ccess **C**lient. It provides simple access to the EUMETSAT data of all satellite missions. As a Python library, it comes with many methods and helpers to use EUMETSATs APIs and services, like Data Store and Data Tailor. It also provides a variety of useful command line utilities for data search, translation and processing.

## Prerequisites

You will need a Python environment to run the library. EUMDAC requires Python **3.11** or higher. We recommend that you install the latest Anaconda Python distribution for your operating system (https://www.anaconda.com/) or use uv to run eumdac e.g. `uvx eumdac` (https://docs.astral.sh/uv/).

## Dependencies

The project uses modern tooling and its dependencies are declared in `pyproject.toml`. The runtime dependencies are:
- `paho-mqtt>=2.1.0`
- `pyyaml>=6.0.3`
- `requests>=2.32.5`
- `urllib3>=2.6.3`

Development dependencies (for linting, formatting, testing, type checking) are grouped under the `dev` dependency group and can be installed with `uv`.

## Installing EUMDAC

### Installing with PIP

The EUMDAC Python package is available through [PyPI](https://pypi.org/):
```bash
pip install eumdac
```

### Installing with Conda

To install EUMDAC on the Anaconda Python distribution, please visit the [EUMETSAT conda-forge page](https://anaconda.org/Eumetsat/repo) for install instructions.
```bash
conda install -c eumetsat-forge eumdac
```

### Installing from source

To install EUMDAC from the development source, clone the repository and install it locally.

```bash
git clone https://gitlab.eumetsat.int/eumetlab/data-services/eumdac.git
cd eumdac
# Install runtime dependencies
uv sync
# Install the package in development mode
uv pip install -e .
```

You can also build a distribution with:

```bash
uv build
```

### Configuration via Environment Variables

All eumdac settings can be configured via `$EUMDAC_*` environment variables:

| Variable | Purpose |
|----------|---------|
| `$EUMDAC_HOME` | Override `~/.eumdac` base directory |
| `$EUMDAC_ENDPOINTS` | Path to custom `endpoints.ini` file |
| `$EUMDAC_<SECTION>_<KEY>` | Override any endpoint (e.g., `$EUMDAC_API`, `$EUMDAC_TAILOR_EPCS`) |

Reserved variables (`$EUMDAC_USER`, `$EUMDAC_PW`) are handled separately for authentication.

**Example:**
```bash
# Point at a dev/proxy instance
export EUMDAC_API="http://localhost:8080"
export EUMDAC_USERP="http://localhost:8081"

python -c "from eumdac.token import URLs; print(URLs().get('token', 'token'))"
# → http://localhost:8080/token
```
**Precedence:** env vars > config file > defaults.


## Authors

Please see the AUTHORS.txt file for more information.

## Developer Notes

Please note that the points in this section are only relevant if you can access the development repository. They do not apply to access via the [public mirror](https://gitlab.eumetsat.int/eumetlab/data-services/eumdac.git).

### Contributing

If you feel like something is missing, should work differently or you find a bug in **eumdac**, please [open an issue on gitlab](https://gitlab.eumetsat.int/eumetlab/data-services/eumdac/issues/new) and select the respective template for feature requests, change requests, or bug reports and fill out the sections.

#### Become a developer
If you would like to propose an implementation for an issue, please get in contact with the project maintainer, [Rafael de la Hoz Sevilla](https://gitlab.eumetsat.int/rafadelahoz), to become a developer on the gitlab project. 

Then create a new branch with a meaningful name relating the branch with the issue, e.g. `feature_download_progress_indicator`. 
If you want to get feedback or discuss design choices of your implementation, while the branch is still under active development, you can already create a *Draft* merge request. Any implementation related conversation should take place in corresponding merge requests.

A *Draft* MR will already enable gitlab to run style checks and simplified unit testing on your work. Once, your development reaches a certain degree of maturity, where the implementation actually solves the issue, you can remove the *Draft* status. This enables enhanced code testing and signals the maintainer, that the branch is ready for review. If the reviewers ask for larger changes, you can always change the MR back to *Draft* for the implementation.

If your MR passes all tests and is accepted by the reviewers, the final decision on when or at all to merge is on the maintainer (product owner). Please be aware, that there could be merge conflicts with other MRs or simply just other solution candidates.

#### Testing
You can avoid failing pipelines by local testing. We use `ruff` (linting and
formatting), `ty` (type checking) and `pytest`, all managed with `uv`.

```bash
uv sync                             # install dependencies into .venv
uv run ruff check                   # lint
uv run ruff format --check          # formatting
uv run ty check                     # type check
uv run pytest -m "not integration"  # fast, offline-safe tests
uv run pytest                       # full suite (integration needs credentials)
```

Integration tests hit live EUMETSAT APIs and require `EUMDAC_USER` and
`EUMDAC_PW` to be set (see *Mocking in Tests* below).

### Mocking in Tests

In Tests, we avoid requests hitting the real Data Services web API, because the test suite should be independent of the actual availability of the web services in order to be fast and reproducible. Since the actual requests are hidden behind the object methods and properties, there are two strategies. We can either mock the low level object doing the requests, or we can mock the responses by the web API. 

For the first case, it might be useful to know, that all objects are lazy loading, which means that the instance creation will not trigger any request. Relevant request are only done on demand and populate some private attributes. This can be used to mock those objects by populating these private attributes 
with mocked values.

**Example**
```python
# mocking the token
credentials = ("abc", "xyz")
token = AccessToken(credentials)
token._access_token = "mock_token_value"
token._expiration = time.time() + 1000

assert token.access_token == "mock_token_value"

# mocking a Collection
datastore = DataStore(token)
my_collection = Collection("MY-COLLECTION-ID", datastore)
my_collection._properties = {"title": "THE COLLECTION TITLE"}

assert my_collection.title == "THE COLLECTION TITLE"
```

For the letter case, we use the library `responses` which allows to register predefined responses for the `requests` library and prevents unregistered requests to pass through. To be more precise, we have a custom `unittest.TestCase` implementation which has the main purpose of recording and replaying responses from the real web services. The idea is to dual-use these tests for integration tests by hitting the real endpoints and for unit tests by replaying the recorded responses. Still there might be some responses, which cannot be reproduced on demand from the real API, e.g. returning a 500 error code by the server when the service is down. For those cases, a test can be excluded when recording and register handcrafted responses.

**Example**
```python
class MyTest(DataServiceTestCase):
    def test_something(self):
        # this is intended to hit real endpoints
        ...

    @unittest.skipIf(INTEGRATION_TESTING, "Reason for skipping, e.g. irreproducible on demand!")
    def test_something_else(self):
        # this should never leave the system
        url = "https://www.foo.bar"
        self.requests_mock.add("GET", url, json={"data": "the data"})
        response = requests.get(url)
        assert response.json() == {"data": "the data"}
```

Note, that in order to hit real endpoints, the environment variables `CONSUMER_KEY`, `CONSUMER_SECRET`, `EUMDAC_USER` and `EUMDAC_PW` need to be set in the test environment. At the moment there is a transition to a new authentication mechanism which requires `EUMDAC_USER` and `EUMDAC_PW` to be set. As the migration is not fully completed at the moment, some tests still require the `CONSUMER_KEY` and `CONSUMER_SECRET` from the old authentication API. This is why to have set all 4 variables when running the integration tests at the moment.
For example, re-recording the frozen responses would work like this:

```bash
INTEGRATION_TESTING= on CONSUMER_KEY=abc CONSUMER_SECRET=xyz EUMDAC_USER=user EUMDAC_PW=pw uv run pytest
```
More information about the mock object library you can find in the [python documentation](https://docs.python.org/3/library/unittest.mock.html).

### Version Management

**Single source of truth:** `pyproject.toml`. Never edit `_meta.py` manually.

```bash
# View
uv version

# Bump
uv version patch     # 4.0.0 → 4.0.1
uv version minor     # 4.0.0 → 4.1.0
uv version major     # 4.0.0 → 5.0.0

# Exact (including dev suffixes)
uv version 4.0.1.dev0
```

#### Release flow

```bash
# 1. Set release version
uv version 4.2.1

# 2. Commit and tag
git add pyproject.toml
git commit -m "Bump to 4.2.1"
git tag v4.2.1
git push --follow-tags
```

#### Dev versions

Use explicit PEP 440 strings:

```bash
uv version 4.0.1.dev0   # development build
uv version 4.0.1        # strip suffix for release
```

#### Runtime

```python
import eumdac

print(eumdac.__version__)
```

## License
This code is licensed under an MIT license. See file LICENSE.txt for details on the usage and distribution terms. No dependencies are distributed as part of this package.

All product names, logos, and brands are property of their respective owners. All company, product and service names used in this website are for identification purposes only
