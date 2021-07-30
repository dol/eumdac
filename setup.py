from setuptools import setup

with open("README.md", mode='r') as file:
    long_description = file.read()

setup(
    name='eumidas',
    version='0.0.1',
    author='Eumetsat',
    author_email='ops@eumetsat.int',
    description='EUMETSAT integrated data access services library',
    long_description=long_description,
    long_description_content_type="text/markdown",
    license='MIT',
    url='https://gitlab.eumetsat.int/Horn/eumidas',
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
    extras_require={"test": ["pytest", "pytest-cov", "responses"]}
)
