# Smart Foundation

Web app for shallow foundation design that hands its results over to BIM: what you calculate here becomes footing families and instances in Revit.

![Smart Foundation: 3D view with group settlement results](docs/screenshot.jpg)

## Calculation to BIM

1. Define supports, loads and the soil profile.
2. Check bearing capacity and settlements.
3. Export to Revit (JSON, schema `foundationapp.revit` 2.0, see [docs/revit-export.md](docs/revit-export.md)).
4. Import the file with the [Revit Foundation Detailing](https://github.com/cbastianM/revit-foundation-detailing) add-in.

## Features

- Interactive 3D, plan and section views
- Bearing capacity (Terzaghi and Meyerhof) with automatic footing sizing
- Elastic and consolidation settlement, individual and group
- Differential settlement checks against NSR-10 limits
- Stress bulbs
- Export to Revit, Excel and DXF

## Tech

Python, FastAPI, NumPy, SciPy, JavaScript (ES modules), three.js. Architecture notes: [docs/architecture.md](docs/architecture.md).

## Run

Requires Python 3.10 or later.

```powershell
pip install -r requirements.txt
```

```powershell
python main.py
```

Then open `http://127.0.0.1:8000`.

## Credits

- Web version: Rodrigo Hernández and Sebastian Martinez.
- Based on CimentApp 2026, the civil engineering thesis by Christopher Benítez and Moisés Gómez (Universidad de Sucre).
