# pygration

`pygration` is a migration-first Python library for projects that want to evolve object models over time without coupling migrations to a storage format.

The library treats migrations as operations over a Python-level document graph. Consumers provide adapters that map their own classes into that graph and back again. That keeps the migration engine independent from YAML, JSON, databases, namedtuples, dataclasses, or any other persistence choice.

## Status

This repository started as a proof of concept around namedtuple scene graphs. It is being refactored into a publishable library with:

- schema mutations expressed as Python migrations
- code generation for runtime classes
- object migrations over deserialized Python instances
- adapter hooks for arbitrary consumer-owned classes

## Development

Create or reuse a virtual environment, then run:

```bash
pytest -q
```
