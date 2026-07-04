# Desktop Pet (lite)

A minimal floating desktop pet for Windows, macOS, and Linux. Pick a GIF pet and a motion style — that's it.

Choose mirroring if the pet is wandering backwards. Fun project for kids. Create as many gif as possible and put them in your pet folder. 

More Ideas: 

Make them say funny things, motivational words.
Add more pets from giphy or create your own using https://magichour.ai/ (you get 3 free without signing up)

Delight your kids :)


## Features

- **Choose pet** — drop `.gif` files into `pet/`, pick one in settings
- **Motion styles** — drift, wander, float, walk, or random
- **Size** — scale the pet from 20% to 200%
- **Animation speed** — slow down or speed up the GIF (10%–400%)
- **Mirror** — flip the pet horizontally (walk mode also turns at edges)
- Drag the pet to move it
- **Startup greeting** — the pet says hello using your Windows username
- Right-click the pet (or use the tray menu) to change pet & motion
- Settings saved to `settings.json`

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
```

Add one or more animated GIFs to the `pet/` folder. **`cheetah.gif`** is used by default if present. **Transparent GIFs** (no solid background in the file) work best — otherwise you may see a box around the pet.

## Run

```bash
python desktop_pet.py
```

## Motions

| Motion | Description |
|--------|-------------|
| **Drift** | Slow, dreamy glide around the screen |
| **Wander** | Short hops with long pauses |
| **Float** | Gentle bob with tiny horizontal drift |
| **Walk** | Straight line left/right; turns at screen edges |
| **Random** | Softly rotates between the styles above |

## Requirements

- Python 3.10+
- PyQt6

## License

Use and modify freely. Add your own pet GIFs — Personal use Only. All the characters are from Giphy. I don't own any of them. Do not commit copyrighted characters without permission.
