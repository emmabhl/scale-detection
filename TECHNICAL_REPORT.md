# Scale bar detection pipeline: technical report

| | |
|---|---|
| What it describes | The pipeline that finds the printed scale bar in a specimen photograph, reads its label (for example "1 mm") and returns the image scale in millimetres per pixel |
| Code | [emmabhl/scale-detection](https://github.com/emmabhl/scale-detection) (command line), and `scale_detection/` + `inference/scale_detection.py` in [bioscan-ml/browser-backend](https://github.com/bioscan-ml/browser-backend) (the HTTP endpoint `/v2/detect-scale`) |
| Used by | the browser backend; the insect segmentation package `insectseg` (option `--scale-bar`); the 640k-image BOLD segmentation run; the scale metadata of BIOSCAN-5M |
| Author | Emma Boehly |
| Written | December 2026 |

Paths starting with `src/` refer to the scale-detection repository; the backend has the same modules under
`scale_detection/`.

The companion report on measuring the insects themselves is `TECHNICAL_REPORT.md` in the
[insect-segmentation](https://github.com/uoguelph-mlrg/insect-segmentation) repository.

---

## Contents

1. [Summary](#1-summary)
2. [Background](#2-background)
3. [Glossary](#3-glossary)
4. [The pipeline at a glance](#4-the-pipeline-at-a-glance)
5. [Step by step](#5-step-by-step)
6. [How each part was chosen](#6-how-each-part-was-chosen)
7. [Validation](#7-validation)
8. [Known limitations](#8-known-limitations)
9. [Reproducing the pipeline](#9-reproducing-the-pipeline)
10. [The browser-backend endpoint](#10-the-browser-backend-endpoint)
11. [Where everything is](#11-where-everything-is)
12. [References](#12-references)

---

## 1. Summary

Many specimen photographs carry a printed **scale bar**: a line of known physical length with a label such as
"1 mm" or "300 µm". The pipeline finds the line, measures its length in pixels, reads the label, and divides:

```
mm per pixel = (label value converted to mm) / (bar length in pixels)
```

Scale bars come in two families, and each has its own route:

- **Normal bars**: a solid line with a text label next to it. A YOLOv8 object detector, trained on about 14,000
  scientific figures, finds the bar and the label. Classical image processing then measures the bar to the pixel,
  and the PaddleOCR text recogniser reads the label.
- **Atypical bars**: two recurring styles that the detector does not handle. One is a white graduated bar on a black
  rectangle with the unit written in the middle. The other is a photographed ruler with millimetre graduations.
  These are recognised first, by matching the image against 19 reference pictures, and measured by dedicated
  routines. If that fails, the normal route is tried.

The pipeline was evaluated on 654 hand-annotated images:

- It found all 151 scale bars and reported none on the 503 images without one.
- It read the value and unit of all 151 labels correctly.
- It measured the bar within 5% of the hand measurement on 148 of the 151 (98.0%; mean error 4.95 px, 1.2%).

In large runs it found a bar on 98.7% of 77,574 "RIG" images, and it supplied the scale for 42,130 of the 640k BOLD
images used for insect segmentation.

Images from the BIOSCAN Keyence robotic imager carry **no** scale bar; they use a fixed calibration instead (2.95 µm
per pixel at 2880×2160; see the segmentation report). This pipeline covers all the other images.

---

## 2. Background

### 2.1 Why the scale matters

Measurements made on images, such as the body area of an insect, come out in pixels. Converting them to physical
units needs the image scale, and any error in the scale passes straight into the result: a 5% error in mm/px is a
10% error in an area. The pipeline was built for the BIOSCAN project at the Centre for Biodiversity Genomics (CBG,
University of Guelph), whose specimen images feed body-size and biomass studies.

### 2.2 Which images have a scale bar

The BIOSCAN images come from several set-ups (BIOSCAN-5M metadata, field `photographer`):

| source | images in BIOSCAN-5M | scale |
|---|---|---|
| CBG Robotic Imager (Keyence microscope) | 5,145,248 | fixed calibration, no bar |
| CBG Photography Group | 10,567 | printed scale bar, or none |
| CBG Robotic Rig | 618 | printed scale bar |
| individual photographers | ~150 | varies |

Bars printed by these set-ups vary in length, colour (black on white or white on black), position and label from
image to image, so the scale has to be read from each image. Most are "normal" bars. The graduated-bar style appears
on some BIOUG images; rulers appear in photographs of larger specimens.

### 2.3 What the pipeline must do

- Run without a human, on tens of thousands of images.
- Cope with any bar colour, length and position.
- **Abstain rather than guess**: when it cannot find both a bar and a readable label, it reports
  `scale_bar_found = false` and no scale, and the caller falls back to something else (another calibration, or no
  physical units).

---

## 3. Glossary

| term | meaning |
|---|---|
| **scale bar** | a line of known physical length drawn on the image |
| **label** | the text giving that length, e.g. "500 µm" |
| **mm/px**, `pixel_to_mm_ratio` | millimetres per pixel: the image scale |
| **YOLO** (YOLOv8) | a family of object detectors (Ultralytics) that return rectangles ("boxes") around objects, each with a class and a confidence |
| **box**, `xyxy` | a rectangle given by its corners (x1, y1, x2, y2) in pixels |
| **OCR** | optical character recognition: reading text from an image |
| **PaddleOCR**, **PP-OCRv5** | an open-source OCR toolkit (Baidu) and its fifth-generation models: a text detector that finds text lines and a recogniser that reads them |
| **keypoint**, **descriptor** | a distinctive point in an image (a corner, a blob) and a numeric fingerprint of its neighbourhood, used to find the same point in another image |
| **ORB**, **AKAZE**, **SIFT** | three standard keypoint detectors and descriptors |
| **homography** | a 3×3 transform mapping one flat picture onto another (shift, rotation, scale, perspective) |
| **RANSAC** | a robust fitting method: fits a model (here a homography) while ignoring wrong matches; the matches it keeps are **inliers** |
| **template matching** | here: finding a known reference picture (a template) inside an image through keypoint matches and a homography |
| **Otsu threshold** | an automatic threshold that splits an image's pixels into two groups (dark/bright) |
| **Scharr operator** | a filter that measures how fast brightness changes: high on edges |
| **PCA** | principal component analysis; here, the main direction of a cloud of pixels |
| **morphological opening/closing/erosion/dilation** | standard operations that remove, fill, shrink or grow shapes in a black-and-white image |
| **skeleton**, **thinning** | reducing shapes to lines one pixel wide |
| **projection profile** | the sum of an image's pixels along each row (horizontal projection) or column (vertical projection) |
| **atypical** | the two scale-bar styles handled by template matching: `graduation_middleunit` and `ruler_photo` |
| **BOLD**, **BIOUG**, **process ID** | the Barcode of Life Data System; BIOUG is the CBG's sample-ID prefix; each specimen record has a process ID (e.g. `BIOUG38212-G08`) used in file names |

---

## 4. The pipeline at a glance

```
                              image
                                │
   1  read the image
                                │
   2  atypical classifier: match keypoints (ORB, AKAZE, SIFT) against 19 reference pictures
      plausible matches only; best score per style > 0.10 ?
        ├─ "graduation_middleunit" ─► 3a  measure the white bar inside the matched region; read its label ─┐
        ├─ "ruler_photo" ───────────► 3b  measure the spacing of the ruler's 1 mm graduations ──────────────┤
        └─ no match                                                                                         │
                                │                       bar found? yes ─► done ◄────────────────────────────┤
                                │                                  no ─► continue below ◄───────────────────┘
   4  YOLOv8m: boxes for "scale bar" and "scale label" (confidence ≥ 0.01; input size ≈ the image's long side)
                                │
   5  pair one bar with one label: label centre within 1.5 × the bar's diagonal; most confident first
                                │
          ┌─────────────────────┴──────────────────────┐
   6  measure the bar (pixels)                   7  read the label
      widen box ► edges (Scharr) ► Otsu             pad crop ► enlarge ► PaddleOCR PP-OCRv5
      ► long thin shapes ► PCA axis ► ends          ► correct misreads ► number + unit ► plausible?
          └─────────────────────┬──────────────────────┘
                                │
   8  mm/px = value × (mm per unit) / bar length in pixels
                                │
      scale_bar_found, pixel_to_mm_ratio, bar length, label value and unit, confidences, flag
```

| step | what | method | code (`src/` here, `scale_detection/` in the backend) |
|---|---|---|---|
| 2 | recognise atypical styles | keypoint template matching | `classifier.py` |
| 3a | graduated bar | thresholding + morphology | `atypical_scalebars.py` (`extract_white_horizontal_shape`) |
| 3b | ruler | morphology + skeleton + projection profiles | `atypical_scalebars.py` (`extract_black_vertical_lines`) |
| 4 | find bar and label | YOLOv8m, 2 classes | `scaledetection.py` (command line) or `inference/scale_detection.py` (backend) |
| 5 | pair bar and label | distance rule | `scaledetection.py` (`match_text_to_bars`) |
| 6 | measure the bar | edges + contours + PCA | `postprocess_scalebar.py` |
| 7 | read the label | PaddleOCR + regular expressions | `ocr.py` |
| 8 | compute the scale | unit conversion | `scaledetection.py` (`get_scale`) |

---

## 5. Step by step

### 5.1 Reading the image

The command line (`src/scaledetection.py`) reads each file with OpenCV. Extensions: jpg, jpeg, png, tif, tiff, bmp.
Reading is abandoned after 15 s (a Unix `SIGALRM` timer), so that one corrupt file on a network disk cannot stall a
batch. The endpoint reads uploads with Pillow (section 10).

### 5.2 Step 2: recognising the atypical styles

`ScaleBarClassifier` (`classifier.py`).

**References.** 19 pictures, one folder per style, in the public Hugging Face dataset
[`emmabhl/atypical-scalebar`](https://huggingface.co/datasets/emmabhl/atypical-scalebar): 8 of graduated bars and 11
of rulers. Their keypoints and descriptors are computed once by `precompute_feature_descriptors.py` and stored as
`src/.precomputed_feature_descriptors/graduation_middleunit.pkl` and `ruler_photo.pkl`. If that folder is missing,
the classifier rebuilds it from the dataset.

**At run time**, for the image converted to grayscale:

1. Keypoints and descriptors are computed with ORB (up to 5,000 keypoints), AKAZE (default settings) and SIFT (up to
   5,000).
2. For each reference picture and each of the three detectors:
   - every reference descriptor is matched to its two nearest image descriptors (brute force; Hamming distance for
     ORB and AKAZE, Euclidean for SIFT);
   - a match is kept only if the nearest is clearly closer than the second: distance < 0.75 × second distance
     (Lowe's ratio test);
   - with at least 6 kept matches, a homography is fitted with RANSAC (reprojection tolerance 4 px);
   - the match counts only if it is **plausible**: the inliers fall on at least 8 distinct image points, and the
     reference picture's outline, mapped through the homography, is convex, 0.1 to 10 times the reference's size
     (square root of the area ratio), and within a factor 2 of its proportions (aspect ratio, and the ratio of
     opposite sides) (`_is_plausible_match`);
   - **score = number of RANSAC inliers / number of keypoints in the reference picture.**
3. For each style, the best score over its pictures and the three detectors is kept. A style is reported if that
   score exceeds 0.10 (`--classifier_score_threshold`). The reported styles are sorted by score and the first is
   processed.
4. The homography maps the reference picture's corners into the image. This four-cornered region tells steps 3a and
   3b where the bar is.

**Why this method.** These styles are a handful of physical objects that recur identically from image to image (the
same graduated-bar overlay, the same kind of ruler). Matching against examples of them needs no training, works with
19 examples, and returns the object's location, which the measurement routines need. A template is accepted if any
one of the three detectors matches it. Section 6.3 explains the choice.

**Why the plausibility check.** A homography fits any 4 point pairs exactly, and the repeated ticks of a ruler let many
reference keypoints match the same few points of an ordinary scale bar or label. Such chance fits pass the score
threshold, but they map the reference's outline onto a twisted shape, usually a speck, whereas a real graduated bar or
ruler is a flat object seen from the front. The limits were checked on 639 of the 654 evaluation images (7.1), the 19
reference pictures and 30 RIG and BOLD images with an ordinary bar. The 44 chance fits above the threshold had at most 5
distinct inlier points and no convex outline. The 32 real matches (best reference per image) had at least 11 distinct
points, a convex outline, a size 0.93 to 1.00 times the reference's, and proportions within 11% of the reference's.

### 5.3 Step 3a: the graduated bar (`graduation_middleunit`)

A white horizontal bar with graduations at the bottom of a black rectangle, the unit printed in the middle.
`extract_white_horizontal_shape` in `atypical_scalebars.py`:

1. Crop the upright rectangle around the matched region; convert to grayscale.
2. Find the black rectangle: Otsu threshold to select dark pixels, then take the bounding box of all of them. This
   box is used only if it is at least 40% of the crop wide and 30% high and wider than it is tall; otherwise the
   whole crop is used.
3. Blur (Gaussian 5×5) and keep the brightest 5% of pixels (threshold at the 0.95 quantile): the bar is white.
4. Morphological opening with a horizontal kernel one eighth of the crop wide. This removes everything that is not
   long and horizontal (digits, graduation ticks). Then dilate (5×1) to rejoin broken pieces.
5. Among the remaining shapes, keep those at least 67% of the crop wide, at least 5 times wider than tall, and in the
   bottom quarter of the crop. **The widest one's width is the bar length in pixels.**
6. If none qualifies, `scale_length_flag` is set. The length then falls back to the widest shape, or to the full crop
   width when that shape is no wider than half the crop.
7. The label is read inside the matched region by the OCR step (5.8), and the scale is computed as in 5.9. Both
   confidences are set to the template-matching score.

### 5.4 Step 3b: the ruler (`ruler_photo`)

A photographed ruler with millimetre graduations. `extract_black_vertical_lines` in `atypical_scalebars.py`:

1. Crop the matched region; grayscale; stretch the contrast between the 2nd and 98th percentiles; invert, so that
   the black graduation lines become bright; add a 1-pixel border.
2. Morphological closing then opening with a vertical kernel (1 px wide, one fifteenth of the crop high). Only
   vertical strokes survive; digits and horizontal edges disappear.
3. Blur (3×3), keep the brightest 5% of pixels, and thin the result to one-pixel lines (`cv2.ximgproc.thinning`,
   which needs the opencv-contrib package).
4. **Find the graduation band.** Sum the line pixels along each row (horizontal projection). The highest peak is the
   band of rows where the graduations are. Its width, measured by `scipy.signal.peak_widths` at 33% of the peak
   height and multiplied by an empirical factor of 1.469, gives a first guess of the number of graduations.
5. Sum the line pixels along each column within that band (vertical projection). Columns containing lines, minus
   outliers beyond the median ± 2 standard deviations, give the span of the graduations. The span divided by
   (guessed number − 1) is a first guess of the spacing.
6. Find the peaks of the vertical projection (`scipy.signal.find_peaks`, at least half the guessed spacing apart).
   Take the gaps between consecutive peaks and drop gaps over 1.5 times the guess (a missed graduation). **The mean
   gap is the graduation spacing in pixels.**
7. **The graduations are assumed to be 1 mm apart**, so mm/px = 1 / spacing. The result is reported as a 1 cm bar
   (`declared_scale_length = 1`, `units = cm`, `measured_scale_length` = 10 × spacing). If no spacing is found, the
   normal route (step 4) is tried.

### 5.5 Step 4: finding the bar and the label with YOLO

- **Model:** YOLOv8m (Ultralytics) trained for two classes: 0 = scale bar, 1 = scale label (section 9.4). The weights
  `best.pt` are in the public Hugging Face repository
  [`emmabhl/yolov8m-ScalebarDetection`](https://huggingface.co/emmabhl/yolov8m-ScalebarDetection) and are downloaded
  to `models/yolov8m_train/weights/best.pt` on first use.
- **Confidence threshold 0.01.** Deliberately low: a faint but correct box must survive to the pairing step, which,
  with the measurement and the label check, does the filtering.
- **Input size follows the image:** the image's longer side, kept between 640 and 2,560 px and rounded to a multiple
  of 32 (`yolo_imgsz` in `utils.py`). By default Ultralytics resizes every image to one fixed size. A scale bar has
  a fixed physical size, so in a large image resized that way it becomes too small to detect: at the default size a
  4,400-px image loses its bar entirely.

### 5.6 Step 5: pairing a bar with its label

`match_text_to_bars` in `scaledetection.py`. Both a bar and a label are required: without the label there is no
length, and without the bar nothing to measure.

- No bar box or no label box: no scale bar.
- One of each: they are paired if the distance between their centres is at most 1.5 × the diagonal of the bar's box
  (`max_distance_ratio`).
- Several: labels are tried from most to least confident, and for each label the bars from most to least confident.
  The first pair within that distance wins.

`scale_bar_confidence` and `text_label_confidence` are the YOLO scores of the chosen bar and label boxes.

### 5.7 Step 6: measuring the bar

`ScalebarProcessor.localize_scalebar_endpoints` in `postprocess_scalebar.py`. The YOLO box is a loose rectangle,
often clipping the bar's ends or including tick marks and part of the label, and any length error passes straight
into the scale. So the bar is measured in the pixels:

1. Widen the box by 25% of its size on each side (within the image), so the bar's ends are inside.
2. Grayscale; stretch the contrast between the 5th and 95th percentiles; add a 1-pixel border.
3. Compute the edge strength (Scharr gradient magnitude), rescale it to 0–255 and split it with an Otsu threshold.
   Working on edges rather than brightness makes the step indifferent to the bar's colour: black on white and white
   on black give the same edges.
4. Find the outer contours and keep:
   - those larger than 1% of the region;
   - among them, the elongated ones (bounding box more than 3 times longer than wide). If none is elongated, the
     largest contour is kept and `scale_length_flag` is set;
   - only the largest, if it is more than 3 times the second largest.
5. Fill the kept contours and erode by one pixel along the long axis (3×1 kernel), undoing the thickening caused by
   the edge step.
6. **Main axis by PCA:** the direction along which the filled pixels spread most. Project every pixel onto it,
   ignore projections beyond the median ± 2 standard deviations (tick marks, stray text), and take the two extreme
   projections as the bar's ends.
7. **Length = the larger of the horizontal and vertical distances between the ends.** This assumes the bar is
   horizontal or vertical.
8. `scale_length_flag` is also set when the length is under 0.66 × the longer side of the YOLO box. The flag is a
   warning only: the scale is still computed and reported.

### 5.8 Step 7: reading the label

`OCRProcessor.extract_text_labels` in `ocr.py`.

- **OCR engine:** PaddleOCR 3.x with the PP-OCRv5 models (in the logs: `PP-OCRv5_server_det` to find text,
  `en_PP-OCRv5_mobile_rec` to read it), with document-orientation, unwarping and text-line-orientation models off.
  It is created once and reused for every image.
- **oneDNN is off** (`enable_mkldnn=False`). With paddlepaddle 3.3 or later and oneDNN on, PP-OCRv5 fails on every
  label (`ConvertPirAttribute2RuntimeAttribute not support`); because OCR errors are caught, the pipeline would then
  report "no scale bar" for every image. With paddlepaddle 3.2 both settings give identical results.
- **Crop:** the label box, padded on the left by 2 × its width, on the right by half its width, and vertically by half
  its height. The generous left padding exists because, for labels like "1 mm", the thin "1" often lies outside the
  box, which locks onto "mm".
- **Preparation:**
  - enlarge short crops to 176 px high (cubic interpolation), because PaddleOCR drops a lone thin "1" at the usual
    30–60 px label height;
  - cap the crop at 640×176 px: large crops from high-resolution images read worse;
  - stretch the contrast between the 1st and 99th percentiles.
- **Reading:**
  - keep text pieces with a recognition score ≥ 0.01, and drop pieces that are just "0" or "O" (stray marks);
  - replace one-character misreads: `l`, `I`, `i`, `|` → `1`; `)`, `?` → `2`;
  - confidence = the lowest score among the kept pieces.
- **Parsing** (`TextParser`):
  - The text must contain a digit and a unit. Units are tried in this order:
    - µm (`µm`, `μm`, `um`, `micrometer`);
    - nm;
    - mm (`mm`, `millimeter`, or an `m` that starts a word or follows a digit);
    - cm.
  - The value is the largest number in the text; a comma counts as a decimal point.
  - Values outside a plausible range are rejected: cm 0.001–10, mm 0.001–100, µm 0.1–1,000, nm 10–1,000.
- **Second pass:** if the first reading yields no value and unit, the crop is binarised (Otsu) and read again.
  Binarisation rescues a serifed "1" that the plain crop misses, but applied to every crop it lost 3 of 6 test
  labels, so it is only a second pass.

### 5.9 Step 8: the scale

```
mm/px = value × factor / bar length in pixels      factor: mm 1, cm 10, µm 0.001, nm 0.000001
```

`scale_bar_found` is true only if this is positive. If the bar could not be measured or the label could not be read
(OCR confidence 0), the result is "no scale bar", with whatever partial values were found.

### 5.10 Output

One record per image (the `Scale` data class in `scaledetection.py`; the endpoint adds `filename`):

| field | meaning |
|---|---|
| `scale_bar_found` | true if a scale was computed |
| `type_` | `normal` (YOLO route), `graduation_middleunit` or `ruler_photo` |
| `measured_scale_length` | bar length in pixels (rulers: 10 × the graduation spacing) |
| `declared_scale_length`, `units` | the label's value and unit (rulers: 1 and `cm`) |
| `pixel_to_mm_ratio` | **the result: millimetres per pixel** (0 or empty when not found) |
| `scale_bar_confidence` | YOLO score of the bar box (atypical: template score) |
| `text_label_confidence` | YOLO score of the label box, **not** the OCR score (atypical: template score) |
| `scale_length_flag` | the bar measurement looked unreliable (5.7 step 8, 5.3 step 6) |
| `orientation`, `orientation_confidence` | placeholders: always empty and 1.0 |

Confidences are detector scores, not calibrated probabilities. `insectseg` flags a scale as low confidence when the
bar score is below 0.30 or the label score below 0.50, the thresholds used to audit the BOLD run.

---

## 6. How each part was chosen

### 6.1 Detection: YOLOv8m

A learned detector was used because normal bars vary too much (thickness, colour, end caps, label position,
surrounding clutter) for hand-written rules to find them reliably, while public training data exists: the Kaggle
"scalebar-dataset" of about 14,000 scientific figures with annotated bars and labels (section 9.4). YOLOv8m is the
medium-sized model of a mature, well-documented family that trains in hours and runs on a CPU.

### 6.2 Measurement and reading: classical image processing and PaddleOCR

The detector's boxes are not precise enough to measure with (5.7), hence the dedicated measurement step, which
measures bars to 1.2% on average (section 7.1).

PaddleOCR reads the label; it was chosen because it read these labels well. Each preparation step of 5.8 (padding,
enlargement, size cap, misread map, second pass) handles a kind of label that was misread without it.

### 6.3 Atypical styles: template matching rather than image embeddings

The white graduated bar and the photographed ruler are not plain lines, so the YOLO route cannot measure them. They
need their own measurement, and therefore a way to recognise them first.

The first classifier (`clip_classifier.py`) embedded the whole image with a pretrained vision model (DINOv2-base;
CLIP was also tried) and compared it by cosine similarity with embeddings of reference images of each style. It did
not work well: what matters is a small part of the image (the scale bar in a corner), while the embedding represents
the whole image, specimen and background included, so the useful signal is drowned by everything else. On a
12-image test the margins were thin (a ruler scored 0.42 and a normal image 0.33, against a threshold of 0.40).

Template matching (5.2) is more restrictive, since it looks for the reference object itself, and it worked better in
practice. It also says *where* the object is, which steps 3a and 3b need.

### 6.4 Rejected: asking a vision-language model

`VLM/` tested Qwen3-VL-8B-Instruct asked to return, in JSON, whether a scale bar is present, its length in pixels,
its label and the resulting mm/px (`VLM/prompt.py`). On the 151 annotated images with a scale bar (7.1):

| | VLM | this pipeline |
|---|---|---|
| bar detected | 100% | 100% |
| value read correctly | 86.8% | 100% |
| unit read correctly | 100% | 100% |
| bar length within 10% | **3.3%** | 98.0% within 5% |

The model can see and read a scale bar but cannot measure pixel lengths, which is the part that matters, so it was
dropped. `VLM/technical_note.md` records how to run Qwen3-VL on the cluster (cache location, truncated JSON).

---

## 7. Validation

### 7.1 Hand-annotated evaluation

`evaluation.ipynb`: 654 BIOUG/CBG images. Each was annotated in Label Studio with rectangles for the bar and the
label, the label's value and unit, and the bar's length in pixels. 151 have a scale bar, 503 do not.

| measure | result |
|---|---|
| scale bar correctly reported present or absent (654) | 100% |
| label value read correctly (151) | 100% |
| label unit read correctly (151) | 100% |
| bar length within 5% of the annotation (151) | 98.0% (148) |
| mean absolute error of the bar length | 4.95 px (1.2% of the length) |

Run time: 2.23 s per image on the evaluation machine. The notebook's error listing names three images, all ruler
photographs. The images are the private Hugging Face dataset `emmabhl/BIOSCAN_scalebar` (7.5). The annotation files
(`data/annot/`, `data/ground_truth_annotations.csv`) are kept on Emma Boehly's computer.

### 7.2 The RIG run

`RIG_images/`: 77,574 specimen photographs provided by the CBG lab, at `/project/aip-gwtaylor/eboehly/RIG_images`
on Killarney. They cannot be shared outside the lab for now. `RIG_images/error_analysis.ipynb` reports:

- a scale bar was found on 76,570 images (98.71%);
- units were mm on 76,551 images and cm on 19;
- 778 images (1.0%) had a bar and a label detected but no scale (label unreadable or bar unmeasurable);
- 3 bars carried the length flag;
- 54 values of mm/px lay outside the interquartile fences (0.0021–0.0160 mm/px).

Per-image results: `RIG_images/results/scale_detection_results.csv`.

### 7.3 The BOLD run

Every image of the 640k BOLD set used for insect segmentation was passed through the pipeline (100 Slurm jobs, one
L40S GPU, 4 CPUs and 32 GB each). A scale bar was read on 42,130 images; nearly all the others are Keyence images,
which use the fixed calibration. In the segmentation analysis:

- 5,022 of 41,315 scale-bar images (12%) had low confidence (bar score < 0.30 or label score < 0.50);
- 23 images gave impossible insect areas, up to 89,461 mm², from ruler-photo errors.

See the segmentation report, section 9.

### 7.4 The endpoint

The browser-backend endpoint was compared with reference results ("same scale" = within 2%):

- 1,000 RIG images on which the RIG run found a bar: a bar found on all 1,000, the same scale on 998;
- 799 BOLD images on which the BOLD run found a bar: a bar found on 796, the same scale on 794;
- 419 BOLD images without a bar (300 Keyence, 119 others): no bar reported on any;
- 11 images with a bar, checked by hand: a bar found on all 11.

### 7.5 BIOSCAN-5M scale metadata

`BIOSCAN-5M/update_scale.ipynb` assigned a scale to the 5,150,850 BIOSCAN-5M images: the Keyence calibration for
5,148,716 and this pipeline for 2,134 non-Keyence images (`BIOSCAN-5M/info/`). The private Hugging Face dataset
`emmabhl/BIOSCAN_scalebar` holds 654 non-Keyence BIOSCAN-5M images, 151 of which carry a scale bar; they are the
images of the hand-annotated evaluation (7.1). The pipeline was only run on them; they were not used for training.

---

## 8. Known limitations

- **A bar without a readable label gives no scale**, by design (5.6).
- **Rulers are assumed to have 1 mm graduations** (5.4). A ruler graduated otherwise gives a wrong scale with no
  warning. Ruler photos are the main source of errors (7.1, 7.3).
- **Bars are assumed horizontal or vertical** (5.7 step 7). A tilted bar is under-measured.
- **Units:** nm, µm, mm and cm only. Any word starting with "m" after a number counts as mm (so "1 m" reads as
  1 mm). The value is the largest number in the label.
- **Only 19 reference pictures.** A new atypical style is not recognised and goes to the YOLO route, which may fail
  or mis-measure it.
- **Confidences** are detector scores, not probabilities. `text_label_confidence` is the label box's YOLO score, not
  the OCR score.
- **Placeholders:** `orientation` and `orientation_confidence` carry no information.

---

## 9. Reproducing the pipeline

### 9.1 Environment

The BOLD and RIG runs used Python 3.12 with:

| package | version |
|---|---|
| numpy | 2.2.2 |
| torch | 2.5.1 |
| ultralytics | 8.3.203 |
| paddlepaddle | 3.2.0 |
| paddleocr | 3.2.0 |
| paddlex | 3.2.1 |
| OpenCV | 4.12/4.13, cluster module, contrib included |

```bash
git clone https://github.com/emmabhl/scale-detection.git
cd scale-detection
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install --force-reinstall --no-deps opencv-contrib-python==4.10.0.84
python -c "import cv2; cv2.ximgproc"          # must not fail: the ruler routine needs opencv-contrib
```

- ultralytics installs `opencv-python`, which provides the same `cv2` module as `opencv-contrib-python`; the last
  one installed wins. The reinstall puts the contrib build, with `cv2.ximgproc`, back in place.
- On the Alliance/Vector clusters, `module load opencv/4.12.0` (or 4.13.0) provides OpenCV instead.

The YOLO weights download automatically on first run (section 5.5). The reference descriptors are committed in
`src/.precomputed_feature_descriptors/`.

### 9.2 Run it

```bash
python src/scaledetection.py --image_dir photos/ --output_dir outputs/      # add --plot for diagnostic figures
```

This writes one JSON file per image in `outputs/` (fields of 5.10). `--image photo.jpg` processes a single file.
The weights path `--model` defaults to `models/yolov8m_train/weights/best.pt`, relative to the current folder. The
other options (`--yolo_conf`, `--max_distance`, `--classifier_score_threshold`, `--nfeatures_ORB`) default to the
values of section 5.

From Python, the same steps as the command line:

```python
import sys, cv2
sys.path.insert(0, "src")
from ultralytics import YOLO
from classifier import ScaleBarClassifier
from scaledetection import ScaleDetectionPipeline
from utils import ensure_model_available, yolo_imgsz

weights = ensure_model_available("models/yolov8m_train/weights/best.pt",
                                 "emmabhl/yolov8m-ScalebarDetection", "best.pt")
clf, yolo, pipe = ScaleBarClassifier(score_threshold=0.10), YOLO(weights), ScaleDetectionPipeline()

image = cv2.cvtColor(cv2.imread("specimen.jpg"), cv2.COLOR_BGR2RGB)
result = None
matches = clf.classify_scale_bar(image)
if matches:
    result = pipe.process_atypical_detections(image, matches[0], "")
if result is None or not result.scale_bar_found:
    h, w = image.shape[:2]
    det = yolo.predict(cv2.cvtColor(image, cv2.COLOR_RGB2BGR), conf=0.01,
                       imgsz=yolo_imgsz(w, h), verbose=False)[0]
    result = pipe.process_yolo_detections(image, det, "")
print(result.scale_bar_found, result.pixel_to_mm_ratio)
```

### 9.3 On a cluster

`ImageSegmentation/scale_detection/submit_scale_detection.sh` runs a folder of images as a Slurm array (this is how
the BOLD run was made, through `run_scale_detection.py` in the same folder):

- 100 shards by default, each with one GPU (YOLO is the only GPU user), 4 CPUs, 32 GB of RAM and 8 h;
- a final job merges the shards; `--resume` reruns only missing or failed images.

`RIG_images/scaledetection.sh` is the simpler single-job version. If PaddleOCR fails to load its MKL libraries,
export `LD_LIBRARY_PATH=<venv>/lib/python3.12/site-packages/paddle/libs:$LD_LIBRARY_PATH`, as that script does.

### 9.4 Retraining the detector

```bash
python YOLO/get_data.py --path original1/scalebar-dataset --data_dir data        # Kaggle credentials needed
python YOLO/convert_jsons_to_yolo.py --data_dir data --validate
python YOLO/train_yolo.py --data_yaml data/data.yaml --model_name yolov8m.pt --epochs 500 --batch 16 --device 0
```

1. `get_data.py` downloads the Kaggle dataset `original1/scalebar-dataset` with `kagglehub`. About 14,000
   scientific images, 933 MB, licence ODbL: 465 electron-microscopy images plus "Microscopy" figures mined from
   Elsevier papers, by GitHub user breeeak (project "chatfigures").
2. `convert_jsons_to_yolo.py` turns each annotation's polygon into an upright box, class 0 for `scalebar` and 1 for
   `scalelabel`, and splits 80/20 into training and validation **in file order, not shuffled**.
3. `train_yolo.py` (or `YOLO/train_yolo.sh` on Slurm, one H100) trains with:
   - starting weights `yolov8m.pt`, input size 1280, batch 16;
   - up to 500 epochs, stopping after 100 without improvement;
   - optional ClearML logging.

The published weights (training arguments on the Hugging Face model card):

- run `train4`, started from an earlier run's `best.pt`;
- seed 0, deterministic, mixed precision;
- default augmentation: colour jitter, translation 0.1, scale 0.5, horizontal flips, mosaic (off for the last 10
  epochs);
- learning rate 0.01, momentum 0.937, weight decay 0.0005.

Training stopped at epoch 269. The best epoch, 170, scores on the validation split: precision 0.976, recall 0.977,
mAP50 0.984, mAP50-95 0.674 (`YOLO/results/`). The model card also lists `emmabhl/BIOSCAN_scalebar`; that dataset
was used only for inference (7.5).

### 9.5 Changing the atypical references

```bash
python src/precompute_feature_descriptors.py --template_root emmabhl/atypical-scalebar
```

- `--template_root` is a Hugging Face dataset or a local folder laid out as `<root>/<style>/*.jpg`.
- The output goes to `src/.precomputed_feature_descriptors/` (`--output_root`), with 5,000 features per detector
  (`--nfeatures`).
- To add a style: add a folder of examples, regenerate, and add a measurement routine in
  `process_atypical_detections` (`scaledetection.py`). Otherwise the new style raises "Unknown atypical scale bar
  type".

### 9.6 Evaluating

`evaluation.ipynb` compares the pipeline's JSON outputs with a Label Studio export (`data/annot/`) and a ground-truth
table (`data/ground_truth_annotations.csv`). These files are on Emma Boehly's computer; the 654 images are the
Hugging Face dataset `emmabhl/BIOSCAN_scalebar` (section 7.1).

---

## 10. The browser-backend endpoint

`POST /v2/detect-scale` with one or more files in the form field `images` returns one record per image (5.10, plus
`filename`):

```bash
curl -X POST http://localhost:5000/v2/detect-scale -F "images=@test/end_to_end/BIOUG38212-G08.6c717ec2.jpg"
```

On that image, the endpoint reports a 300 µm bar and `pixel_to_mm_ratio` ≈ 0.00101; use it to check a new
installation.

- **Code:** `inference/scale_detection.py` runs the steps; `scale_detection/` holds the modules (settings in
  `scale_detection/config.py`). `services.py` loads the YOLO model, the classifier and the OCR model once at start-up.
- **Reading:** uploads are opened with Pillow and turned upright from their EXIF orientation (phone photos are often
  stored sideways).
- **Settings:** the `scale_detection` section of `config/config.yaml`:
  - `classifier_score_threshold` 0.1;
  - `classifier_nfeatures` 5000;
  - `max_distance_ratio` 1.5;
  - `yolo_conf_threshold` 0.01;
  - `yolo_model_path` `scale_detection/models/yolov8m_train/weights/best.pt`, downloaded from `yolo_model_repo` if
    missing.
- **Tests:** `test/functional/scale_detection_smoke.py` and `test/end_to_end/test_scale_detection_api.py`. They check
  the response format, not the values; the example image above checks the values.
- **With insect segmentation:** the `pixel_to_mm_ratio` returned here can be passed as `mm_per_px` to
  `/v2/segment-insect` to get areas in mm².

---

## 11. Where everything is

| what | where |
|---|---|
| research code | github.com/emmabhl/scale-detection |
| backend code | github.com/bioscan-ml/browser-backend (private): `scale_detection/`, `inference/scale_detection.py` |
| YOLO weights | huggingface.co/emmabhl/yolov8m-ScalebarDetection (public) |
| atypical references | huggingface.co/datasets/emmabhl/atypical-scalebar (public); descriptors in `src/.precomputed_feature_descriptors/` |
| training data | Kaggle `original1/scalebar-dataset` |
| evaluation images (654 non-Keyence BIOSCAN-5M images, inference only) | Hugging Face dataset `emmabhl/BIOSCAN_scalebar` (private) |
| training curves | `YOLO/results/` |
| evaluation annotations | Emma Boehly's computer |
| VLM experiment | `VLM/` |
| RIG images and results | `/project/aip-gwtaylor/eboehly/RIG_images` on Killarney (provided by the CBG lab; not shareable outside the lab for now); `RIG_images/results/scale_detection_results.csv` |
| BOLD run results | `scale_detection/results/scale_detection_results.csv` in the ImageSegmentation repository (stored with Git LFS); merged into `outputs/fusion_full/fusion_full_calibrated.{parquet,csv}` there |
| BIOSCAN-5M scale metadata notebooks | `BIOSCAN-5M/` |
| slides | `Model proposal + Scale bar detection results.key` (Keynote; the scale-bar slides follow slides on another project) |

---

## 12. References

- YOLOv8: Jocher, Chaurasia and Qiu, "Ultralytics YOLOv8", 2023, github.com/ultralytics/ultralytics
- PaddleOCR and PP-OCRv5: github.com/PaddlePaddle/PaddleOCR
- ORB: Rublee, Rabaud, Konolige and Bradski, "ORB: an efficient alternative to SIFT or SURF", ICCV 2011
- AKAZE: Alcantarilla, Nuevo and Bartoli, "Fast explicit diffusion for accelerated features in nonlinear scale
  spaces", BMVC 2013
- SIFT: Lowe, "Distinctive image features from scale-invariant keypoints", International Journal of Computer Vision,
  2004
- RANSAC: Fischler and Bolles, "Random sample consensus: a paradigm for model fitting with applications to image
  analysis and automated cartography", Communications of the ACM, 1981
- Otsu thresholding: Otsu, "A threshold selection method from gray-level histograms", IEEE Transactions on Systems,
  Man, and Cybernetics, 1979
- Thinning (OpenCV `ximgproc`, Zhang-Suen): Zhang and Suen, "A fast parallel algorithm for thinning digital
  patterns", Communications of the ACM, 1984
- Training data: kaggle.com/datasets/original1/scalebar-dataset
- Qwen3-VL-8B-Instruct: huggingface.co/Qwen/Qwen3-VL-8B-Instruct
- BIOSCAN-5M: Gharaee et al., "BIOSCAN-5M: A Multimodal Dataset for Insect Biodiversity", arXiv 2406.12723
