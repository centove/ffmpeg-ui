"""Parse ``ffmpeg -h`` style output into a structured option model.

Planned (step 1): run ``-encoders``, ``-decoders``, ``-muxers``, ``-demuxers``,
``-filters``, ``-hwaccels`` and ``-pix_fmts``, then ``-h encoder=X``,
``-h muxer=X`` and ``-h filter=X`` per component. Each option becomes an
entry with its type, range, default and named choices. Results are cached
per install, keyed by binary path, version and build configuration.
"""
