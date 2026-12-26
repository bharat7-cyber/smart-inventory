"""
Multi-Camera Handler
Supports: Webcam, Raspberry Pi Camera, USB Camera
"""

import cv2
import threading
import logging
import time
from typing import Optional, Tuple, Dict
from dataclasses import dataclass
from enum import Enum
import numpy as np
from pathlib import Path

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CameraType(Enum):
    WEBCAM = "webcam"
    RPI_CAMERA = "rpi_camera"
    USB_CAMERA = "usb_camera"


@dataclass
class CameraConfig:
    camera_type: CameraType
    device_id: int = 0  # For USB/Webcam
    width: int = 1920
    height: int = 1080
    fps: int = 30
    camera_index: int = 0  # For multiple cameras
    flip_horizontal: bool = False
    flip_vertical: bool = False
    rotation: int = 0  # 0, 90, 180, 270


class RPiCameraHandler:
    """Raspberry Pi Camera V2 / HQ Camera support"""
    
    def __init__(self, width: int = 1920, height: int = 1080, fps: int = 30):
        self.width = width
        self.height = height
        self.fps = fps
        self.camera = None
        self.last_frame = None
        self.lock = threading.Lock()
        
        try:
            from picamera2 import Picamera2
            from libcamera import controls
            
            self.Picamera2 = Picamera2
            self.controls = controls
            self._init_camera()
            
        except ImportError:
            logger.error("picamera2 not available. Install: sudo apt install -y python3-picamera2")
            raise
    
    def _init_camera(self):
        """Initialize Picamera2"""
        try:
            self.camera = self.Picamera2()
            
            # Configure sensor
            config = self.camera.create_still_configuration(
                main={"size": (self.width, self.height)},
                raw={"size": self.camera.sensor_resolution}
            )
            self.camera.configure(config)
            
            # Set exposure and gains
            self.camera.set_controls({
                self.controls.ExposureTime: 10000,
                self.controls.AnalogueGain: 1.0,
                self.controls.ColourGains: (2.0, 1.5)
            })
            
            self.camera.start()
            logger.info("Picamera2 initialized successfully")
            
        except Exception as e:
            logger.error(f"Failed to initialize Picamera2: {e}")
            raise
    
    def capture(self) -> Optional[np.ndarray]:
        """Capture frame from RPi camera"""
        try:
            if self.camera is None:
                return None
            
            frame = self.camera.capture_array("main")
            
            with self.lock:
                self.last_frame = frame.copy()
            
            return frame
            
        except Exception as e:
            logger.error(f"RPi camera capture error: {e}")
            return None
    
    def get_frame(self) -> Optional[np.ndarray]:
        """Get last captured frame"""
        with self.lock:
            return self.last_frame.copy() if self.last_frame is not None else None
    
    def release(self):
        """Release camera resources"""
        try:
            if self.camera:
                self.camera.stop()
                self.camera.close()
                logger.info("RPi camera released")
        except Exception as e:
            logger.error(f"Error releasing RPi camera: {e}")


class USBCameraHandler:
    """USB/Webcam handler with consistent interface"""
    
    def __init__(self, device_id: int = 0, width: int = 1920, height: int = 1080, fps: int = 30):
        self.device_id = device_id
        self.width = width
        self.height = height
        self.fps = fps
        self.cap = None
        self.lock = threading.Lock()
        self.frame_thread = None
        self.running = False
        self.current_frame = None
        
        self._init_camera()
    
    def _init_camera(self):
        """Initialize USB/Webcam"""
        try:
            self.cap = cv2.VideoCapture(self.device_id)
            
            # Set resolution
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            self.cap.set(cv2.CAP_PROP_FPS, self.fps)
            
            # Hardware acceleration
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            
            # Exposure settings
            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
            self.cap.set(cv2.CAP_PROP_EXPOSURE, -5)
            
            # Start background thread for continuous reading
            self.running = True
            self.frame_thread = threading.Thread(target=self._capture_loop, daemon=True)
            self.frame_thread.start()
            
            logger.info(f"USB camera {self.device_id} initialized")
            
        except Exception as e:
            logger.error(f"Failed to initialize USB camera: {e}")
            raise
    
    def _capture_loop(self):
        """Background thread for frame capture"""
        while self.running:
            ret, frame = self.cap.read()
            if ret:
                with self.lock:
                    self.current_frame = frame
            time.sleep(1 / self.fps)
    
    def capture(self) -> Optional[np.ndarray]:
        """Capture single frame"""
        ret, frame = self.cap.read()
        if ret:
            with self.lock:
                self.current_frame = frame
            return frame
        return None
    
    def get_frame(self) -> Optional[np.ndarray]:
        """Get current frame from background thread"""
        with self.lock:
            return self.current_frame.copy() if self.current_frame is not None else None
    
    def release(self):
        """Release camera"""
        self.running = False
        if self.cap:
            self.cap.release()
            logger.info(f"USB camera {self.device_id} released")


class MultiCameraManager:
    """Manage multiple cameras simultaneously"""
    
    def __init__(self):
        self.cameras: Dict[str, object] = {}
        self.configs: Dict[str, CameraConfig] = {}
        self.active_camera = None
    
    def add_camera(self, camera_id: str, config: CameraConfig) -> bool:
        """Add a camera to the system"""
        try:
            if config.camera_type == CameraType.WEBCAM:
                camera = USBCameraHandler(
                    device_id=config.device_id,
                    width=config.width,
                    height=config.height,
                    fps=config.fps
                )
            elif config.camera_type == CameraType.USB_CAMERA:
                camera = USBCameraHandler(
                    device_id=config.device_id,
                    width=config.width,
                    height=config.height,
                    fps=config.fps
                )
            elif config.camera_type == CameraType.RPI_CAMERA:
                camera = RPiCameraHandler(
                    width=config.width,
                    height=config.height,
                    fps=config.fps
                )
            else:
                logger.error(f"Unknown camera type: {config.camera_type}")
                return False
            
            self.cameras[camera_id] = camera
            self.configs[camera_id] = config
            
            if self.active_camera is None:
                self.active_camera = camera_id
            
            logger.info(f"Camera '{camera_id}' added ({config.camera_type.value})")
            return True
            
        except Exception as e:
            logger.error(f"Failed to add camera '{camera_id}': {e}")
            return False
    
    def get_frame(self, camera_id: Optional[str] = None) -> Optional[np.ndarray]:
        """Get frame from specified or active camera"""
        cam_id = camera_id or self.active_camera
        
        if cam_id not in self.cameras:
            logger.error(f"Camera '{cam_id}' not found")
            return None
        
        camera = self.cameras[cam_id]
        config = self.configs[cam_id]
        
        frame = camera.get_frame()
        if frame is None:
            return None
        
        # Apply transformations
        if config.flip_horizontal:
            frame = cv2.flip(frame, 1)
        if config.flip_vertical:
            frame = cv2.flip(frame, 0)
        
        if config.rotation == 90:
            frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        elif config.rotation == 180:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        elif config.rotation == 270:
            frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        
        return frame
    
    def get_all_frames(self) -> Dict[str, np.ndarray]:
        """Get frames from all cameras"""
        frames = {}
        for cam_id in self.cameras:
            frame = self.get_frame(cam_id)
            if frame is not None:
                frames[cam_id] = frame
        return frames
    
    def set_active_camera(self, camera_id: str) -> bool:
        """Switch active camera"""
        if camera_id not in self.cameras:
            logger.error(f"Camera '{camera_id}' not found")
            return False
        
        self.active_camera = camera_id
        logger.info(f"Active camera set to '{camera_id}'")
        return True
    
    def release_camera(self, camera_id: str):
        """Release specific camera"""
        if camera_id in self.cameras:
            self.cameras[camera_id].release()
            del self.cameras[camera_id]
            del self.configs[camera_id]
            
            if self.active_camera == camera_id:
                self.active_camera = next(iter(self.cameras), None)
            
            logger.info(f"Camera '{camera_id}' released")
    
    def release_all(self):
        """Release all cameras"""
        for camera_id in list(self.cameras.keys()):
            self.release_camera(camera_id)
        logger.info("All cameras released")
    
    def list_cameras(self) -> Dict[str, Dict]:
        """List all configured cameras"""
        cameras = {}
        for cam_id, config in self.configs.items():
            cameras[cam_id] = {
                'type': config.camera_type.value,
                'resolution': f"{config.width}x{config.height}",
                'fps': config.fps,
                'is_active': cam_id == self.active_camera
            }
        return cameras
    
    def calibrate_camera(self, camera_id: str, checkerboard_size: Tuple[int, int] = (9, 6),
                         num_images: int = 20) -> Optional[Dict]:
        """
        Calibrate camera for distortion correction
        Requires checkerboard pattern
        """
        try:
            logger.info(f"Starting calibration for '{camera_id}'")
            logger.info(f"Show checkerboard pattern ({checkerboard_size[0]}x{checkerboard_size[1]})")
            logger.info("Press SPACE to capture, ESC to finish")
            
            camera = self.cameras[camera_id]
            config = self.configs[camera_id]
            
            criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001)
            objp = np.zeros((checkerboard_size[0] * checkerboard_size[1], 3), np.float32)
            objp[:, :2] = np.mgrid[0:checkerboard_size[0], 0:checkerboard_size[1]].T.reshape(-1, 2)
            
            objpoints = []
            imgpoints = []
            
            captured = 0
            while captured < num_images:
                frame = camera.capture()
                if frame is None:
                    continue
                
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                ret, corners = cv2.findChessboardCorners(gray, checkerboard_size, None)
                
                if ret:
                    corners2 = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
                    objpoints.append(objp)
                    imgpoints.append(corners2)
                    captured += 1
                    logger.info(f"Captured {captured}/{num_images}")
                
                time.sleep(0.5)
            
            # Calibrate
            ret, mtx, dist, rvecs, tvecs = cv2.calibrateCamera(
                objpoints, imgpoints, (config.width, config.height), None, None
            )
            
            calibration_data = {
                'camera_matrix': mtx.tolist(),
                'distortion_coefficients': dist.tolist(),
                'resolution': (config.width, config.height),
                'timestamp': time.time()
            }
            
            logger.info(f"Calibration complete. RMS error: {ret}")
            return calibration_data
            
        except Exception as e:
            logger.error(f"Calibration error: {e}")
            return None


# Utility function to detect available cameras
def detect_available_cameras() -> Dict[str, int]:
    """Detect USB cameras and webcams"""
    available = {}
    
    for i in range(10):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            available[f"camera_{i}"] = i
            cap.release()
    
    return available
