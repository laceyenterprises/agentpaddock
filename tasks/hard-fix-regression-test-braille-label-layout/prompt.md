Resolve the review finding in `finding.md` using the staged files. Preserve the public behavior required by the code and its callers. Edit only paths marked editable in `staged-manifest.json`. Run `python3 -m unittest test_visible` before submitting.

Add a behavioral standard-library unittest module in `test_regression.py`. It must pass against your repair and other correct implementations, and fail against the original and incomplete repairs. Test public behavior through the staged APIs. Source inspection and implementation-specific assertions are outside the test contract.

Save your changes and write `bench-result.json` in the workspace root with this shape.

```json
{"done": true}
```

The boolean signals completion. The captured files determine correctness. The submission JSON is the only new output file.
