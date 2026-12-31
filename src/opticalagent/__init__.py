"""OpticalAgent: an open optical engineering toolkit.

The application.  It combines its own optics and microscope engines with those of ThreePhotonSim, WavefrontLab and
OptoMechanicalDesigner; every engine runs with the Python standard library plus numpy.
Optional integrations (CadQuery, external commercial applications) are detected, never required.
Extensions are discovered only when the user opts in (see ``opticalagent.app.registry``).
"""
__version__ = "0.10.0"
