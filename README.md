# scale-detection

Reads the printed scale bar in a specimen photograph, a line with a label such as "1 mm" or "300 µm", and returns
the image scale in millimetres per pixel.

It was built for the BIOSCAN specimen images of the Centre for Biodiversity Genomics (University of Guelph). The same
code runs in the BIOSCAN browser backend (`/v2/detect-scale`) and in the insect segmentation package `insectseg`.

**Full documentation: [TECHNICAL_REPORT.md](TECHNICAL_REPORT.md)**. It explains how every step works and why it was
chosen, the validation results, known limitations, and how to retrain the detector.

## How it works

1. **Atypical styles first.** Keypoint template matching (ORB, AKAZE, SIFT) against reference pictures recognises two
   styles that need their own measurement:
   - a white graduated bar on a black rectangle (`graduation_middleunit`);
   - a photographed ruler (`ruler_photo`, assumed to have 1 mm graduations).
2. **Otherwise, YOLO.** A YOLOv8m detector finds the scale bar and its label. Its input size follows the image, so
   that small bars in large images are not lost.
3. **Measure the bar.** Edges, contours and the bar's main axis (PCA) give its length in pixels.
4. **Read the label.** PaddleOCR (PP-OCRv5) reads it; the number and unit (nm, µm, mm, cm) are parsed.
5. **Compute** mm per pixel = label value in mm / bar length in pixels.

When no bar and readable label are found, the result is `scale_bar_found: false` rather than a guess.

## Install

Python 3.10–3.12.

```bash
git clone https://github.com/emmabhl/scale-detection.git
cd scale-detection
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install --force-reinstall --no-deps opencv-contrib-python==4.10.0.84   # see the note below
python -c "import cv2; cv2.ximgproc"                                        # must not fail
```

**OpenCV.** ultralytics installs `opencv-python`, which provides the same `cv2` module as `opencv-contrib-python`. The
ruler routine needs the contrib build (`cv2.ximgproc`), hence the reinstall. On the Alliance/Vector clusters you can
use `module load opencv/4.12.0` instead.

**PaddleOCR.** `requirements.txt` pins the versions of the validated runs (3.2.0). Newer versions also work: `ocr.py`
turns oneDNN off, without which paddlepaddle 3.3 and later fail on every label.

The YOLO weights ([emmabhl/yolov8m-ScalebarDetection](https://huggingface.co/emmabhl/yolov8m-ScalebarDetection))
download automatically on first use to `models/yolov8m_train/weights/best.pt`. The template descriptors are
committed in `src/.precomputed_feature_descriptors/`. If that folder is missing, they are rebuilt from
[emmabhl/atypical-scalebar](https://huggingface.co/datasets/emmabhl/atypical-scalebar).

## Use

```bash
python src/scaledetection.py --image photo.jpg --output_dir outputs/
python src/scaledetection.py --image_dir photos/ --output_dir outputs/ --plot
```

`--image_dir` processes the `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff` and `.bmp` files directly inside the folder
(not subfolders). One JSON file per image is written to `--output_dir`; `--plot` also saves diagnostic figures.

Other options:

| option | default |
|---|---|
| `--model` | `models/yolov8m_train/weights/best.pt` (downloaded if missing) |
| `--yolo_conf` | 0.01 |
| `--max_distance` | 1.5 (label-to-bar distance, in bar diagonals) |
| `--classifier_score_threshold` | 0.1 |
| `--nfeatures_ORB` | 5000 |
| `-v` | verbose logging |

Output, for example:

```json
{
  "scale_bar_found": true,
  "measured_scale_length": 296.0,
  "declared_scale_length": 300.0,
  "units": "um",
  "pixel_to_mm_ratio": 0.0010135,
  "orientation": null,
  "scale_bar_confidence": 0.533,
  "scale_length_flag": false,
  "text_label_confidence": 0.782,
  "orientation_confidence": 1.0,
  "type_": "normal"
}
```

- `pixel_to_mm_ratio` is the result.
- `type_` is `normal`, `graduation_middleunit` or `ruler_photo`.
- The two confidences are YOLO box scores (template score for the atypical styles), not calibrated probabilities.
- `scale_length_flag` marks a bar measurement that looked unreliable.
- `orientation` and `orientation_confidence` are placeholders.

## Repository layout

```
src/
  scaledetection.py               pipeline (ScaleDetectionPipeline, Scale) and command line
  classifier.py                   template matching for the atypical styles
  atypical_scalebars.py           measurement of graduated bars and rulers
  postprocess_scalebar.py         bar length from a YOLO box
  ocr.py                          label reading and parsing
  utils.py                        weight download, YOLO input size
  precompute_feature_descriptors.py  rebuild the template descriptors
  .precomputed_feature_descriptors/  template descriptors (committed)
YOLO/                             training data download, conversion, training (train_yolo.sh: Slurm)
evaluation.ipynb                  evaluation on 654 hand-annotated images (annotations not in the repository)
VLM/                              rejected alternative: Qwen3-VL-8B reading the scale bar
RIG_images/                       run on 77,574 CBG images and its error analysis
BIOSCAN-5M/                       scale metadata for BIOSCAN-5M (Keyence or scale bar)
TECHNICAL_REPORT.md               full documentation
```

## Retrain the detector

```bash
python YOLO/get_data.py --path original1/scalebar-dataset --data_dir data        # Kaggle credentials needed
python YOLO/convert_jsons_to_yolo.py --data_dir data --validate
python YOLO/train_yolo.py --data_yaml data/data.yaml --model_name yolov8m.pt --epochs 500 --batch 16 --device 0
```

`YOLO/train_yolo.sh` runs the same steps on a Slurm cluster. Details: TECHNICAL_REPORT.md, section 9.4.

## Maintainer

Emma Boehly ([emmabhl](https://github.com/emmabhl)).
