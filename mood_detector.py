import os
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '2'

import cv2
import time
import requests
from deepface import DeepFace

# ---> ESP32 CONFIGURATION <---
ESP32_IP = "http://192.168.137.223"  # Match your active hotspot ESP32 IP
AUTO_RESET_SECONDS = 5.0             # Clears name automatically 5s after person walks away

# Load fast Haar Cascade to detect if someone is standing in front of camera
face_cascade = cv2.CascadeClassifier(
    cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
)

# Initialize offline text-to-speech engine
try:
    import pyttsx3
    engine = pyttsx3.init()
    engine.setProperty('rate', 150)
    has_tts = True
except Exception:
    has_tts = False


def open_webcam():
    """Auto-detects and opens the active Windows webcam using DirectShow/MSMF across indices 0-1."""
    backends = [
        ("DirectShow", cv2.CAP_DSHOW),
        ("MSMF", cv2.CAP_MSMF),
    ]
    for index in [0, 1]:
        for name, backend in backends:
            cap = cv2.VideoCapture(index, backend)
            if cap.isOpened():
                time.sleep(0.3)
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    print(f"[CAMERA] Opened webcam on index {index} ({name})")
                    return cap
            cap.release()

    # Fallback to default backend
    for index in [0, 1]:
        cap = cv2.VideoCapture(index)
        if cap.isOpened():
            ret, frame = cap.read()
            if ret and frame is not None and frame.size > 0:
                print(f"[CAMERA] Opened webcam on index {index} (Default backend)")
                return cap
        cap.release()

    return None


def speak_mood(mood_text):
    """Speaks out the detected mood."""
    if has_tts:
        try:
            engine.say(mood_text)
            engine.runAndWait()
        except Exception:
            pass


def register_student(student_name):
    """Registers the student on ESP32 so the LCD and Chrome dashboard update immediately."""
    url = f"{ESP32_IP}/set_student"
    try:
        res = requests.get(url, params={'student': student_name}, timeout=2.5)
        if res.status_code == 200:
            print(f"[ESP32] Registered student: '{student_name}'")
            return True
    except requests.exceptions.RequestException as e:
        print(f"[ESP32] Connection warning: {e}")
    return False


def send_mood_to_esp32(student_name, mood, score, emotions):
    """Transmits detection payload to ESP32 /update endpoint."""
    url = f"{ESP32_IP}/update"
    payload = {
        'student': student_name,
        'mood': mood,
        'score': f"{score:.1f}",
        'neutral': f"{emotions.get('neutral', 0.0):.1f}",
        'happy': f"{emotions.get('happy', 0.0):.1f}",
        'angry': f"{emotions.get('angry', 0.0):.1f}",
        'sad': f"{emotions.get('sad', 0.0):.1f}",
        'fear': f"{emotions.get('fear', 0.0):.1f}",
        'surprise': f"{emotions.get('surprise', 0.0):.1f}",
        'disgust': f"{emotions.get('disgust', 0.0):.1f}"
    }
    try:
        response = requests.post(url, data=payload, timeout=2.5)
        if response.status_code == 200:
            print(f"[ESP32] Synced: {student_name} -> {mood} ({score:.1f}%)")
    except requests.exceptions.RequestException as e:
        print(f"[ESP32] Transmission failed: {e}")


def draw_name_input_overlay(frame, typed_text, reason="NEW STUDENT"):
    """Draws an on-screen typing box with auto-scaled text that always fits inside the borders."""
    h_frame, w_frame = frame.shape[:2]
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w_frame, h_frame), (10, 12, 18), -1)
    cv2.addWeighted(overlay, 0.72, frame, 0.28, 0, frame)

    box_w = min(560, w_frame - 40)
    box_h = 165
    x1 = (w_frame - box_w) // 2
    y1 = (h_frame - box_h) // 2
    x2, y2 = x1 + box_w, y1 + box_h

    cv2.rectangle(frame, (x1, y1), (x2, y2), (25, 30, 40), -1)
    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 220, 255), 2)

    # Auto-scale header text so it never overflows the box width
    header_text = f"{reason}: TYPE NAME & PRESS ENTER"
    max_text_w = box_w - 40
    font_scale = 0.65
    thickness = 2
    (text_w, _), _ = cv2.getTextSize(header_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
    if text_w > max_text_w:
        font_scale = font_scale * (max_text_w / text_w)
        (text_w, _), _ = cv2.getTextSize(header_text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)

    text_x = x1 + (box_w - text_w) // 2
    cv2.putText(frame, header_text, (text_x, y1 + 42),
                cv2.FONT_HERSHEY_SIMPLEX, font_scale, (0, 220, 255), thickness)

    # Input field rectangle
    cv2.rectangle(frame, (x1 + 20, y1 + 62), (x2 - 20, y1 + 112), (12, 14, 20), -1)
    cv2.rectangle(frame, (x1 + 20, y1 + 62), (x2 - 20, y1 + 112), (120, 140, 160), 1)

    cursor = "_" if int(time.time() * 2) % 2 == 0 else ""
    cv2.putText(frame, typed_text + cursor, (x1 + 32, y1 + 95),
                cv2.FONT_HERSHEY_SIMPLEX, 0.78, (255, 255, 255), 2)

    # Center footer instructions inside the box
    footer_text = "Backspace: Delete | Enter: Confirm | Esc: Cancel"
    (foot_w, _), _ = cv2.getTextSize(footer_text, cv2.FONT_HERSHEY_SIMPLEX, 0.44, 1)
    foot_x = x1 + (box_w - foot_w) // 2
    cv2.putText(frame, footer_text, (foot_x, y1 + 142),
                cv2.FONT_HERSHEY_SIMPLEX, 0.44, (180, 190, 200), 1)


def run_mood_capture_app():
    cap = open_webcam()
    if cap is None:
        print("Error: Could not open the webcam. Check Windows Camera Privacy permissions or close other apps using the camera.")
        return

    window_name = "Student Mood Detection"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

    active_student = ""
    entering_name = True        # Start directly in on-screen name entry mode
    input_buffer = ""
    input_reason = "START SESSION"

    current_result = None
    capture_count = 0
    analyzing = False
    last_face_seen_time = time.time()

    print("\n" + "-" * 58)
    print(" CONTROLS (No need to restart script for new students):")
    print("  - Type name + ENTER : Register / Switch student on-screen")
    print("  - SPACEBAR          : Capture & analyze mood (unlimited pics)")
    print("  - 'n'               : Switch to a new student anytime")
    print("  - 'c'               : Clear result overlay")
    print("  - 'f'               : Toggle full screen")
    print("  - 'q'               : Quit")
    print("-" * 58 + "\n")

    while True:
        ret, frame = cap.read()
        if not ret or frame is None:
            print("Failed to read webcam frame.")
            break

        h_frame, w_frame = frame.shape[:2]

        # Check if a person is currently in front of the camera
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(80, 80))
        if len(faces) > 0:
            last_face_seen_time = time.time()

        # Auto-reset if an active student captured at least 1 pic and walked away for 5 seconds
        if (not entering_name and active_student and capture_count > 0 and
                (time.time() - last_face_seen_time) > AUTO_RESET_SECONDS):
            print(f"[AUTO-RESET] {active_student} stepped away. Ready for next student.")
            active_student = ""
            current_result = None
            capture_count = 0
            input_buffer = ""
            input_reason = "NEXT PERSON DETECTED"
            entering_name = True
            register_student("NONE")

        # --- MODE 1: ON-SCREEN NAME ENTRY ---
        if entering_name:
            draw_name_input_overlay(frame, input_buffer, input_reason)
            cv2.imshow(window_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (13, 10):  # ENTER key
                clean_name = input_buffer.strip()
                if clean_name:
                    active_student = clean_name
                    capture_count = 0
                    current_result = None
                    entering_name = False
                    last_face_seen_time = time.time()
                    register_student(active_student)
            elif key in (8, 127):  # BACKSPACE
                input_buffer = input_buffer[:-1]
            elif key == 27 and active_student:  # ESC (cancel if someone was already active)
                entering_name = False
            elif 32 <= key <= 126:  # Printable characters
                if len(input_buffer) < 22:
                    input_buffer += chr(key)
            continue

        # --- MODE 2: MOOD CAPTURE & ANALYSIS ---
        if analyzing:
            cv2.putText(frame, f"Analyzing mood for {active_student}...", (30, 45),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 165, 255), 2)
            cv2.imshow(window_name, frame)
            cv2.waitKey(1)

            try:
                analysis = DeepFace.analyze(
                    img_path=frame,
                    actions=['emotion'],
                    enforce_detection=False,
                    detector_backend='opencv'
                )

                if analysis:
                    face = analysis[0]
                    dominant = face.get('dominant_emotion', 'neutral')
                    emotions = face.get('emotion', {})
                    score = emotions.get(dominant, 0.0)
                    capture_count += 1

                    current_result = {
                        'student': active_student,
                        'pic_num': capture_count,
                        'mood': dominant.capitalize(),
                        'score': score,
                        'region': face.get('region', {}),
                        'all_emotions': emotions
                    }

                    print(f"\n--> {active_student} [Pic #{capture_count}]: {current_result['mood']} ({score:.1f}%)")
                    print("Detailed Breakdown:")
                    for emo, val in sorted(emotions.items(), key=lambda x: x[1], reverse=True):
                        print(f"  {emo.capitalize():<10}: {val:5.1f}%")

                    send_mood_to_esp32(active_student, current_result['mood'], score, emotions)
                    speak_mood(f"{active_student} looks {dominant}")

            except Exception as e:
                print(f"Analysis error: {e}")

            analyzing = False
            last_face_seen_time = time.time()

        # Top status badge showing current student + picture count + 5s auto-reset countdown
        idle_elapsed = time.time() - last_face_seen_time
        badge_text = f"Student: {active_student} | Captures: {capture_count}"
        if capture_count > 0 and len(faces) == 0:
            remaining = max(0, int(AUTO_RESET_SECONDS - idle_elapsed))
            badge_text += f" | Auto-reset in {remaining}s"

        cv2.rectangle(frame, (15, 12), (15 + len(badge_text) * 10 + 20, 44), (15, 18, 25), -1)
        cv2.putText(frame, badge_text, (24, 34),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 220, 255), 2)

        # Visual UI Overlay (Bottom-Right Corner)
        if current_result:
            region = current_result['region']
            x, y, w, h = region.get('x', 0), region.get('y', 0), region.get('w', 0), region.get('h', 0)
            if w > 0 and h > 0:
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 120), 2)

            box_w = 260
            emotions = current_result['all_emotions']
            sorted_emos = sorted(emotions.items(), key=lambda item: item[1], reverse=True)
            box_h = 35 + (len(sorted_emos) * 20) + 12

            x_end = w_frame - 15
            x_start = x_end - box_w
            y_end = h_frame - 40
            y_start = y_end - box_h

            overlay = frame.copy()
            cv2.rectangle(overlay, (x_start, y_start), (x_end, y_end), (15, 15, 15), -1)
            cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)
            cv2.rectangle(frame, (x_start, y_start), (x_end, y_end), (50, 60, 70), 1)

            header_str = f"{current_result['mood']} ({current_result['score']:.0f}%)"
            cv2.putText(frame, header_str, (x_start + 12, y_start + 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 120), 2)

            for i, (emo, val) in enumerate(sorted_emos):
                y_pos = y_start + 48 + (i * 20)
                is_dominant = (emo.lower() == current_result['mood'].lower())
                color = (0, 255, 120) if is_dominant else (200, 200, 200)
                text = f"{emo.capitalize():<9}: {val:4.1f}%"
                cv2.putText(frame, text, (x_start + 12, y_pos),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1)

        cv2.putText(frame, "SPACE: Capture | 'n': Next Student | 'c': Clear | 'f': Fullscreen | 'q': Quit",
                    (20, h_frame - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (230, 230, 230), 1)

        cv2.imshow(window_name, frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord(' '):
            analyzing = True
        elif key == ord('n'):
            input_buffer = ""
            input_reason = "SWITCH STUDENT"
            entering_name = True
        elif key == ord('c'):
            current_result = None
        elif key == ord('f'):
            current_prop = cv2.getWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN)
            if current_prop == cv2.WINDOW_FULLSCREEN:
                cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_NORMAL)
            else:
                cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)
        elif key == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    run_mood_capture_app()