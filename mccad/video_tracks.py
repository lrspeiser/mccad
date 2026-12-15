"""Object-independent frame measurements in a reference view."""

import cv2 as cv
import numpy as np
from scipy.optimize import linear_sum_assignment

from .video_frames import frames, still


def view(image, box):
    x, y, u, v = box
    return image[y:v, x:u]


def color_mask(hsv, color):
    hue = cv.cvtColor(np.uint8([[list(bytes.fromhex(color.rgb[1:]))]]), cv.COLOR_RGB2HSV)[0, 0, 0]
    dist = np.abs(hsv[:, :, 0].astype(np.int16) - int(hue))
    return (
        (np.minimum(dist, 180 - dist) * 2 <= color.hue_tolerance_deg)
        & (hsv[:, :, 1] <= color.saturation_max)
        & (hsv[:, :, 1] >= color.saturation_min)
        & (hsv[:, :, 2] >= color.value_min)
    ).astype("uint8") * 255


class Camera:
    def __init__(self, reference, anchors):
        self.gray = cv.cvtColor(reference, cv.COLOR_BGR2GRAY)
        self.points = None
        if anchors:
            mask = np.zeros_like(self.gray)
            for box in anchors:
                view(mask, box)[:] = 255
            self.points = cv.goodFeaturesToTrack(self.gray, 160, 0.025, 10, mask=mask)
            if self.points is None or len(self.points) < 12:
                raise ValueError("Choose textured stationary anchor regions")

    def solve(self, img):
        if self.points is None:
            return np.eye(2, 3), 0, 0.0
        g = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
        p, st, err = cv.calcOpticalFlowPyrLK(
            self.gray, g, self.points, None, winSize=(19, 19), maxLevel=3
        )
        ok = (st > 0) & (err < 23)
        a, b = self.points[ok], p[ok]
        if len(a) < 12:
            return None, 0, None
        m, inl = cv.estimateAffinePartial2D(a, b, ransacReprojThreshold=3)
        if (
            m is None
            or inl.sum() < 12
            or inl.mean() < 0.45
            or not 0.8 < np.linalg.norm(m[0, :2]) < 1.25
        ):
            return None, 0, None
        sel = inl.ravel() > 0
        residual = np.linalg.norm(a[sel] @ m[:, :2].T + m[:, 2] - b[sel], axis=1)
        return m, int(inl.sum()), round(float(np.quantile(residual, 0.9)), 3)


class Tracker:
    def __init__(self, cfg, info, ref):
        self.cfg = cfg
        self.w, self.h = info["width"], info["height"]
        self.roi = cfg.roi or [0, 0, self.w, self.h]
        for x, y, u, v in [
            self.roi,
            *cfg.anchors,
            *[z.box for z in cfg.zones],
            *([cfg.template] if cfg.template else []),
        ]:
            if not (0 <= x < u <= self.w and 0 <= y < v <= self.h):
                raise ValueError("Use ordered inspection frame boxes within the image")
        self.camera = Camera(ref, cfg.anchors)
        self.ref = ref
        self.ids = 0
        self.last = []
        if cfg.template:
            self.patch = cv.cvtColor(view(ref, cfg.template), cv.COLOR_BGR2GRAY)
            if (
                self.patch.std() < 6
                or min(self.patch.shape) < 5
                or any(
                    a > b
                    for a, b in zip(self.patch.shape, view(ref, self.roi).shape[:2], strict=True)
                )
            ):
                raise ValueError("Use a textured template smaller than the search area")
        self.closing = cv.getStructuringElement(cv.MORPH_ELLIPSE, (5, 5))
        self.full = np.full((self.h, self.w), 255, np.uint8)

    def measure(self, img, index):
        m, inliers, error = self.camera.solve(img)
        self.last, last = [], self.last
        record = {
            "i": index,
            "inliers": inliers,
            "registration_p90_px": error,
            "spots": [],
            "zones": {z.name: None for z in self.cfg.zones},
            "crowded": False,
        }
        if m is None:
            return record
        record["matrix"] = m.round(6).tolist()
        aligned = cv.warpAffine(
            img, m, (self.w, self.h), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP
        )
        valid = cv.warpAffine(
            self.full, m, (self.w, self.h), flags=cv.INTER_NEAREST | cv.WARP_INVERSE_MAP
        )
        c = self.cfg
        hsv = cv.cvtColor(aligned, cv.COLOR_BGR2HSV)
        hidden = color_mask(hsv, c.occluder) if c.occluder else np.zeros_like(valid)
        hidden[valid == 0] = 255
        color = np.zeros_like(valid)
        if c.template:
            z = cv.matchTemplate(
                cv.cvtColor(view(aligned, self.roi), cv.COLOR_BGR2GRAY),
                self.patch,
                cv.TM_CCOEFF_NORMED,
            )
            _, best, _, (x, y) = cv.minMaxLoc(z)
            h, w = self.patch.shape
            # Ambiguous duplicate peaks cannot establish identity.
            z[max(0, y - h // 2) : y + h // 2 + 1, max(0, x - w // 2) : x + w // 2 + 1] = -1
            if best >= c.template_score and best - z.max() > 0.04:
                x += self.roi[0]
                y += self.roi[1]
                color[y : y + h, x : x + w] = 255
            else:
                # A missing or non-unique template cannot establish a clear passage.
                return record
        elif c.color:
            color = color_mask(hsv, c.color)
        else:
            diff = cv.absdiff(
                cv.GaussianBlur(aligned, (7, 7), 0), cv.GaussianBlur(self.ref, (7, 7), 0)
            )
            color[diff.max(axis=2) >= c.difference_threshold] = 255
        if c.template and np.any(color & hidden):
            return record
        color = cv.morphologyEx(color, cv.MORPH_CLOSE, self.closing)
        color[hidden > 0] = 0
        for zone in c.zones:
            if view(hidden, zone.box).mean() / 255 < c.occlusion_limit:
                record["zones"][zone.name] = round(float(view(color, zone.box).mean() / 255), 4)
        contours, _ = cv.findContours(
            view(color, self.roi),
            cv.RETR_EXTERNAL,
            cv.CHAIN_APPROX_SIMPLE,
            offset=tuple(self.roi[:2]),
        )
        spots = []
        for contour in contours:
            area = cv.contourArea(contour)
            if area < c.min_area_px and not c.template:
                continue
            if area <= 0:
                continue
            x, y, w, h = cv.boundingRect(contour)
            if view(hidden, [x, y, x + w, y + h]).mean() / 255 >= c.occlusion_limit:
                continue
            circular = 4 * np.pi * area / max(1, cv.arcLength(contour, True) ** 2)
            if not c.template and (area > c.max_area_px or circular < c.min_roundness):
                record["crowded"] = True
                continue
            moments = cv.moments(contour)
            spots.append(
                {
                    "point": [round(moments[k] / area, 2) for k in ("m10", "m01")],
                    "box": [x, y, x + w, y + h],
                    "area": round(area, 1),
                }
            )
        if len(spots) > 50:
            record["crowded"] = True
            return record
        if last and spots:
            costs = np.linalg.norm(
                np.array([p["point"] for p in last])[:, None]
                - np.array([p["point"] for p in spots]),
                axis=2,
            )
            for i, j in zip(*linear_sum_assignment(costs), strict=True):
                if costs[i, j] > c.max_step_px:
                    continue
                if not 0.45 < last[i]["area"] / spots[j]["area"] < 2.2:
                    continue
                if (costs[i] <= costs[i, j] + 3).sum() > 1 or (
                    costs[:, j] <= costs[i, j] + 3
                ).sum() > 1:
                    continue
                spots[j]["track"] = last[i]["track"]
        for spot in spots:
            if "track" not in spot:
                self.ids += 1
                spot["track"] = self.ids
        record["spots"] = spots
        self.last = spots
        return record


def measure(p, info, cfg):
    begin = cfg.interval.start_s if cfg.interval else 0
    end = cfg.interval.end_s if cfg.interval else info["duration_s"]
    count = (end - begin) * cfg.fps
    if end > info["duration_s"] + 0.001 or not 2 <= count <= 18000:
        raise ValueError("Choose 2 to 18,000 samples within the recording")
    tracker = Tracker(cfg, info, still(p, info, cfg.reference_s))
    info.update(start_s=begin, end_s=end, fps=cfg.fps)
    records = [
        tracker.measure(img, i)
        for i, img in enumerate(frames(p, info, begin, end - begin, cfg.fps))
    ]
    if abs(len(records) - count) > 1.05 or len(records) < 2:
        raise ValueError("Incomplete decoded interval")
    info["samples"] = len(records)
    return records
