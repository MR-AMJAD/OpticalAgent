# Extensions

An extension is an importable Python module with one function:

```python
from opticalagent.app.registry import EngineSpec

def register(reg):
    reg.register(EngineSpec(
        "my_engine", "What it computes", run=my_run,
        inputs={"wavelength_nm": {"unit": "nm", "required": True}},
        outputs=("...",), validity=("...",), python_deps=("numpy",)))
```

Enable it explicitly:

```
set OPTICALAGENT_EXTENSIONS=my_extension          (Windows)
export OPTICALAGENT_EXTENSIONS=my_extension       (Linux / macOS)
python -m opticalagent engines
```

Rules

* Extensions depend on `opticalagent`; `opticalagent` never imports an extension by name. The same holds for the core and the
  three libraries: an extension imports them directly (`wavefrontlab`, `threephotonsim`, `optomechanicaldesigner`,
  `opticalagent_core`), they never import it.
* An extension that fails to import is reported in `Registry.extension_errors`; the public engines keep working.
* Installed packaging entry points are not scanned, so behaviour does not depend on what else is installed.
* Engine names must be unique; `register(..., replace=True)` is required to override a public engine and the origin
  label changes accordingly.
* `python -m opticalagent examples` always uses public engines only.
