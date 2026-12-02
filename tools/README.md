# suite_corpus

`suite_corpus.py` writes all of `corpus.hirsel` from the JSON-Schema-Test-Suite files
vendored in `suite/tests`. They are the `validation/tests` files of the suite at
`e2a68a15cd490750fd6b95e604e4054d7d978d1f` that have a case for release 2020, less the files
whose every case repeats a law in `laws.hirsel` (`restates_a_law`, see the package README). Run it after
changing the vendored files or the generator, and use `--check` to confirm the committed
file is current.

```sh
# From the package root; the argument is the hirsel executable that formats the output.
tools/suite_corpus.py --check "$(command -v hirsel)"
tools/suite_corpus.py "$(command -v hirsel)"
```

To move the pin, replace `suite/tests` with the files of the new commit, set `PIN` in the
tool, and run it. It names each file that has no case for release 2020; delete those.

The tool needs Python 3.8 or later and nothing else.
