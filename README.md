# eumidas

EUMETSAT integrated data access services library

**eumidas** is a python library to seamlessly interact with the EUMETSAT Data Services from within client code.


## Installing eumidas

```bash
git clone git@gitlab.eumetsat.int:Horn/eumidas.git
cd eumidas
pip install .
```

## Contributing

If you feel like something is missing, should work differently or you find a bug in **eumidas**, plese open an issue
on gitlab https://gitlab.eumetsat.int/Horn/eumidas/-/issues and select the respective template for feature requests,
change requests, or bug reports and fill out the sections.

If you would like to propose an implementation for an issue, please get in contact with the project maintainer to become a
developer on the gitlab project. Create a new branch with a meaningfull name relating the branch with the issue, e.g. `feature_download_progress_indicator`. If you want to get feedback or discuss design choices of your implementation, while
the branch is still under active development, you can already create a *Draft* merge request. 
Any implementation related conversation should take place in corresponding merge requests.
A *Draft* MR will already enable gitlab to run style checks and simplified unit testing on your work. Once, your development reaches a certain degree of maturity, where the implementation actually solves the issue, you can remove the *Draft* status. This enables enhanced code testing and signalizes the maintainer, that the branch is ready for review.
If the reviewers ask for larger changes, you can always change the MR back to *Draft* for the implementation.

If your MR passes all tests and is accepted by the reviewers, the final decission on when or at all to merge is on the maintainer (product owner). Please be aware, that there could be merge conflicts with other MRs or simply just other solution candidates.

### Developer Notes

You can avoid failing pipelines by local testing. We are using `flake8` and `pytest`, which you can already use locally.

```bash
pip install .[test]
flake8 eumidas/
pytest tests/
```

Or you can use `tox` to run the entire testing pipeline.
