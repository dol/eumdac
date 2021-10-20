import os
from setuptools import setup

here = os.path.abspath(os.path.dirname(__file__))
bindir = os.path.join(here, "bin")
about = {}
with open(os.path.join(here, "eumidas", "__version__.py")) as f:
    exec(f.read(), about)

with open("README.md", mode="r") as file:
    readme = file.read()

setup(
    name=about["__title__"],
    version=about["__version__"],
    description=about["__description__"],
    long_description=readme,
    long_description_content_type="text/markdown",
    author=about["__author__"],
    author_email=about["__author_email__"],
    url=about["__url__"],
    license=about["__license__"],
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "Programming Language :: Python",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.7",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: Implementation :: CPython",
        "Programming Language :: Python :: Implementation :: PyPy",
        "Operating System :: OS Independent",
    ],
    packages=["eumidas"],
    package_data={"eumidas": ["endpoints.ini"]},
    python_requires=">=3.7",
    install_requires=["requests>=2.5.0"],
    extras_require={"test": ["pytest", "pytest-cov", "responses"]},
    scripts=[os.path.join(bindir, "eumidas")],
)
