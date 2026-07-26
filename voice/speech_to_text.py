import sounddevice as sd
import numpy as np
import speech_recognition as sr
import tempfile
import wave


class SpeechToText:

    def __init__(self):
        self.recognizer = sr.Recognizer()

    def listen(self, duration=5):

        try:
            print("Listening...")

            fs = 44100

            recording = sd.rec(
                int(duration * fs),
                samplerate=fs,
                channels=1,
                dtype=np.int16
            )

            sd.wait()

            with tempfile.NamedTemporaryFile(
                suffix=".wav",
                delete=False
            ) as f:

                with wave.open(f.name, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(fs)
                    wf.writeframes(recording.tobytes())

                with sr.AudioFile(f.name) as source:
                    audio = self.recognizer.record(source)

            text = self.recognizer.recognize_google(audio)

            print("Recognized:", text)

            return text

        except Exception as e:
            print("Speech Error:", e)
            return ""