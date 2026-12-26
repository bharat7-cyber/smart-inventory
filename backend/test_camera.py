# test_camera.py

from services.cv.detection_service import detection_service

detection_service.process_camera_stream(
    camera_index=0
)