# road2osm

An experiment that extracts road properties from a phone's GPS, accelerometer and gyroscope recordings and turns them into **suggestions** for [OpenStreetMap](https://www.openstreetmap.org).

> **Status:** Early stage. It reads recordings, splits the road into 100 m segments and gives each segment a roughness score. Two passes of the same 9.8 km route with the same load ranked its 25 m segments almost the same way (rank correlation 0.91; 0.82 with the effect of speed removed).

## Idea

Drive recordings are analysed with signal processing (DSP) and machine learning. Long-term goals:

- road smoothness
- road type
- estimated speed
- speed bumps and potholes
- traffic lights and their duration

road2osm never writes to OpenStreetMap on its own. It only produces suggestions; a human reviews and approves each one.

## First version: road smoothness

1. **Record:** Drive the same route several times in the same direction, adding passes over time. Passes at different speeds are useful.
2. **Split:** Divide the road into 100 m segments that cover the same place in every pass. *(done)*
3. **Score:** Give each segment a roughness score corrected for speed. Stops and moments when the phone was moved are left out. *(first version done)*
4. **Consistency:** Check whether a segment gets a similar score in every pass. *(good for two passes with one car)*
5. **Compare:** Compare the scores with ratings made by eye without seeing the scores.
6. **Suggest:** Use the result as a hint for the OSM [`smoothness`](https://wiki.openstreetmap.org/wiki/Key:smoothness) tag. That tag describes which vehicles can use the road, not how much it shakes, so a human decides.

**Vehicles:** A car, a loaded car and a bicycle shake differently on the same road. The vehicle type is stored with each recording and scores are not compared across types. Bicycle recordings are optional for the first version.

## Later: machine learning

1. **Baseline:** The simple roughness score above. Machine learning is used only if it does better.
2. **A small model:** Predicts the by-eye rating from shaking, speed and vehicle type. It runs on your own computer.
3. **Telling speed bumps from potholes:** Once there are more examples.

The model is tested on roads it never saw in training. Passes of the same road never go into both training and test data; otherwise the model could memorise the road and look better than it is. This needs recordings and ratings from several different roads.

## Usage

Requires Python 3.10 or newer and numpy:

```
python -m pip install -r requirements.txt
```

Try it with synthetic recordings:

```
python -m road2osm example
python -m road2osm score data/example/car/pass1 data/example/car/pass2
```

### Phone app

`android/` holds a small Android app (Android 10 or newer) with two modes:

- **Record** runs on the phone that lies still in the vehicle. Choose the vehicle, start, and do not touch it until the end; the screen can be off.
- **Mark** runs on a passenger's phone. A tap marks a bump, pothole or surface change; *Rough road* is tapped once where it starts and once where it ends.

Tap a recording in the list to see its score, tilt, speed and shaking on the phone. The phone computes the same scores as the desktop; the route is drawn without a map, because the app has no internet permission. There is a light theme and a true black one for OLED screens.

Both modes save a zip in `Download/road2osm` on the phone. Copy it anywhere under `data/`, for example `data/phone/`; the vehicle type is stored inside. In the review app, **Marks** goes through them one by one: click the chart to move a mark to the right place, then press Enter to accept it or Delete to drop it.

The app has no internet permission, so it cannot send recordings anywhere by itself. To build it, install the Android SDK and run `./gradlew assembleDebug` in `android/`. On a 9.8 km drive recorded with both apps on the same phone, its scores ranked the 100 m segments almost exactly like Sensor Logger's (rank correlation 0.99) and were 4% higher.

### Sensor Logger

Recordings from other tools work too. Use [Sensor Logger](https://www.tszheichoi.com/sensorlogger) with the Accelerometer, Gravity, Gyroscope and Location sensors enabled, and export as zip. Put the phone in the same place every time, on a surface where it does not slide. Save each file in the folder of its vehicle type:

| Folder | Vehicle |
| --- | --- |
| `data/car/` | car |
| `data/car-loaded/` | car with a heavy load |
| `data/bicycle/` | bicycle |

Name the files `pass1.zip`, `pass2.zip` and so on; the app's own file names can contain a street name.

```
python -m road2osm split data/car/pass1.zip
python -m road2osm score data/car/pass1.zip data/car/pass2.zip
```

The first recording is the reference route; the others are matched to it, so they must be driven in the same direction. Use `--length 25` for shorter segments.

To see where a segment is, get a map link for a distance along the route. The links contain real coordinates, so do not share the ones near your home:

```
python -m road2osm where data/car/pass1.zip 8200
```

The other way round, `find` tells how far along the route a place is. Give it `"latitude, longitude"` or the address of an openstreetmap.org map centred on the place. Its output contains no coordinates:

```
python -m road2osm find data/car/pass1.zip "40.00415, -39.98672"
```

Tests: `python -m unittest`

### Review app

```
python -m road2osm app
```

Opens a page in the browser with the recordings in `data/`: a map, charts along the route, labels and by-eye ratings.

- Click or drag on the chart, or click the map, to pick a place; then choose a label or press its number.
- Drag a label above the chart to move it.
- Scroll to zoom the chart, hold Shift to move along it.
- **Rate** hides the scores while you rate the surface of each 100 m by eye:

  | Rating | The road |
  | --- | --- |
  | 1 | Smooth, you feel nothing |
  | 2 | Small cracks or patches, no reason to slow down |
  | 3 | Shakes the car, but you keep your speed |
  | 4 | You slow down or steer around holes |
  | 5 | You crawl; a low car could be damaged |

  Rate the surface only, not traffic, curves, slopes or a single speed bump. To remove a wrong rating, go to its segment with the arrows and press **Delete**.
- Recordings are grouped by road and direction, found from their GPS lines. The pencil gives the road a name; new passes of the same road take it over. **Compare** lists the recordings that share most of the route first.
- **Copy for Claude** copies the values and labels of the selection, or of the visible part, without coordinates.

Labels are stored with their coordinates in `data/labels.json`, so they also appear on other recordings of the same road, in either direction. Road names are kept in `data/roads.json`. The page is only reachable from your own computer. Map images come from openstreetmap.org, which can therefore see which area you are looking at; recordings and labels are never sent.

### Comparing with OpenStreetMap

The **OSM** page lists the bumps you have labelled. *Check OSM* asks the public [Overpass](https://overpass-api.de) server which `traffic_calming` features exist in a rounded area of roughly 20 to 28 km per side, so it does not learn where your bumps or your route are. For each missing bump, a link opens the OSM editor at that place; you add it yourself, with your own account, after making sure it is really there. Nothing is written to OSM automatically, and guesses made by the program are never listed.

### Finding speed bumps

The **Bumps** page of the review app lists the places that look like a bump on the chosen road, strongest first. **Label** opens such a place in Review, where you decide what it is. To see how well the search works on a new road, label the bumps you know before you open this page. The same report in the terminal:

```
python -m road2osm bumps data/phone/2026-01-01_10-00-00_car.zip
```

It uses every pass of the same road in `data/`, in the same direction and with the same vehicle type; a pass counts if it covers at least half of the route. If two apps recorded the same drive, only one of them is used. Give several recordings to choose the passes yourself.

It looks for short jolts that stand out from the road around them in every pass, and reports how many of your labelled bumps are among them compared with random guessing. This is an experiment: on the first road, with two passes, its 36 best spots included 13 of 18 labelled bumps (2.5 expected by chance). It was developed on that same road, so expect less elsewhere, and it cannot yet tell a speed bump from a pothole. The output contains no coordinates.

### How the score works

The score is the RMS vertical acceleration between 1 and 20 Hz, in m/s², scaled to a speed of 30 km/h. It assumes that shaking grows with speed to the power 0.85. That value was measured from two passes of the same road with one loaded car (0.87, 90% interval 0.77 to 0.97); other vehicles may differ.

**Tilt** is shown next to the score: how much the car's nose and sides move up and down (RMS, in degrees), from the gyroscope. Slopes longer than about 20 m are removed. A car crossing a pothole slowly shakes little but still tilts, so tilt can show bad road that the score misses. Sharp turns are left out and shown as `turn`. Braking and a sudden start of a slope still cause some tilt. It is not part of the score yet.

## Privacy

Raw recordings are not put in this repository, because the places where they start and end can reveal where you live. It is best to start and stop recording away from home. Recordings stay on your computer in `data/`; that folder and common recording formats are excluded by `.gitignore`.

## Relationship to OpenStreetMap

This project is not affiliated with or endorsed by the OpenStreetMap Foundation.

## License

Copyright (C) 2026 Ejderhan Sarp Bayram

The app includes [Leaflet](https://leafletjs.com), which has its own [BSD 2-Clause license](road2osm/web/leaflet/LICENSE).

This project is licensed under the GNU General Public License version 3 (GPL-3.0). The full text is in [LICENSE](LICENSE). Anyone who distributes the code or a modified version must keep the copyright notices and the license text, and provide the source code under the same license.
