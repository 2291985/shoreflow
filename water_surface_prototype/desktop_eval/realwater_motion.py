"""Dry-bank pose estimation for versioned desktop clip replay."""
import cv2
import numpy as np


ZOOM_LIMIT = .01
ANGLE_LIMIT_DEG = .5
WARP_LIMIT_PX = 12.
LK = dict(winSize=(21,21), maxLevel=3)


class BankMotion:
    def __init__(self, anchor, static, water):
        self.anchor = anchor
        safe = cv2.erode(static.astype(np.uint8), np.ones((23,23), np.uint8),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0)
        # Cap each tile's contribution and require several occupied tiles.
        self.points = []
        self.tiles = []
        self.extent = np.zeros(2)
        if np.any(safe):
            x,y,w,h = cv2.boundingRect(safe)
            self.extent = np.array([w,h])
            for row in range(4):
                for col in range(4):
                    tile = np.zeros_like(safe)
                    ys = slice(y+h*row//4, y+h*(row+1)//4)
                    xs = slice(x+w*col//4, x+w*(col+1)//4)
                    tile[ys,xs] = safe[ys,xs]
                    points = cv2.goodFeaturesToTrack(anchor, 5, .02, 6, mask=tile)
                    if points is not None:
                        self.points.extend(points.reshape(-1,2))
                        self.tiles.extend([4*row+col]*len(points))
        self.points = np.asarray(self.points,dtype=np.float32).reshape(-1,2)
        self.tiles = np.asarray(self.tiles)
        # Image corners bound interpolation support. Water corners bound the
        # calibration error relevant to velocities and relative frame motion.
        h,w = anchor.shape
        self.image = np.float64([[0,0],[0,h-1],[w-1,0],[w-1,h-1]])
        x,y,w,h = cv2.boundingRect(water.astype(np.uint8))
        self.water = np.float64([[x,y],[x,y+h-1],[x+w-1,y],[x+w-1,y+h-1]]) if w and h else self.image

    @staticmethod
    def shift(matrix, points):
        return points @ (matrix[:,:2]-np.eye(2)).T + matrix[:,2]

    def estimate(self, frame, pose_id, static_limit):
        info = dict(features=len(self.points), tracks=0, inliers=0, inlier_tiles=0,
                    inlier_ratio=None, rms_px=None, scale=None, angle_deg=None,
                    max_water_shift_px=None, max_image_shift_px=None,
                    reason="STATIC_REFERENCE_UNRELIABLE")
        if len(self.points) < 8:
            return info, None
        p = self.points.reshape(-1,1,2)
        q, ok, _ = cv2.calcOpticalFlowPyrLK(self.anchor, frame, p, None, **LK)
        if q is None or not ok.any():
            return info, None
        tracked = ok.ravel().astype(bool) & np.isfinite(q.reshape(-1,2)).all(axis=1)
        indices = np.flatnonzero(tracked)
        if not len(indices):
            return info, None
        back, ok_back, _ = cv2.calcOpticalFlowPyrLK(frame, self.anchor, q[indices], None, **LK)
        if back is None:
            return info, None
        fb = np.linalg.norm((back - p[indices]).reshape(-1,2), axis=1)
        indices = indices[ok_back.ravel().astype(bool) & (fb <= .75)]
        source, dest = p[indices].reshape(-1,2), q[indices].reshape(-1,2)
        info["tracks"] = len(indices)
        if len(source) < 8:
            return info, None
        matrix, mask = cv2.estimateAffinePartial2D(source, dest, method=cv2.RANSAC,
                                                   ransacReprojThreshold=.65, maxIters=2000)
        if matrix is None or not np.isfinite(matrix).all():
            return info, None
        kept = mask.ravel().astype(bool)
        if not kept.any():
            return info, None
        good = source[kept]
        error = good @ matrix[:,:2].T + matrix[:,2] - dest[kept]
        rms = float(np.sqrt(np.mean(np.sum(error**2,axis=1))))
        scale = float(np.hypot(*matrix[:,0]))
        angle = float(np.degrees(np.arctan2(matrix[1,0],matrix[0,0])))
        water_shift = float(np.linalg.norm(self.shift(matrix,self.water),axis=1).max())
        image_shift = float(np.linalg.norm(self.shift(matrix,self.image),axis=1).max())
        info.update(inliers=len(good), inlier_tiles=len(set(self.tiles[indices[kept]])),
                    inlier_ratio=len(good)/len(source), rms_px=rms, scale=scale, angle_deg=angle,
                    max_water_shift_px=water_shift, max_image_shift_px=image_shift)
        if (len(good) < 8 or info["inlier_tiles"] < 4 or info["inlier_ratio"] < .65
                or rms > .5 or np.any(np.ptp(good,axis=0) < np.maximum(12,.35*self.extent))):
            return info, None
        if abs(scale-1) > ZOOM_LIMIT:
            info["reason"] = "CAL_CONFIGURATION_CHANGED"
        elif abs(angle) > ANGLE_LIMIT_DEG or (
                image_shift > WARP_LIMIT_PX if pose_id == "bank_stabilized_v1" else water_shift > static_limit):
            info["reason"] = "CAMERA_MOVED"
        else:
            info["reason"] = "OK"
        return info, matrix
