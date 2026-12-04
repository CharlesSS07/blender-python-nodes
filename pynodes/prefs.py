import bpy
from bpy.props import StringProperty

PKG = __package__


class PNPreferences(bpy.types.AddonPreferences):
    bl_idname = PKG

    python: StringProperty(name="Default Python", subtype="FILE_PATH",
                           description="Interpreter with ipykernel for 'Python' kernels. Empty: auto-detect")
    browser: StringProperty(name="Browser for HTML", subtype="FILE_PATH",
                            description="Chromium-family browser used headless to render HTML outputs. "
                                        "Empty: auto-detect (Chrome, Chromium, Edge, Vivaldi)")
    ffmpeg: StringProperty(name="ffmpeg", subtype="FILE_PATH",
                           description="ffmpeg used for video playback. Empty: auto-detect")

    def draw(self, context):
        from .kernels import environment

        lay = self.layout
        lay.prop(self, "python")
        lay.label(text="Detected: " + (environment.default_python(self.python) or "none (use Create Kernel "
                                                                                    "Environment)"))
        lay.prop(self, "browser")
        lay.label(text="Detected: " + (environment.find_browser(self.browser) or "none: HTML shows as text"))
        lay.prop(self, "ffmpeg")
        lay.label(text="Detected: " + (environment.find_tool("ffmpeg", self.ffmpeg) or "none: video shows no "
                                                                                      "playback"))
        lay.operator("pynodes.create_env", icon="PACKAGE")


class _Defaults:
    python = ""
    browser = ""
    ffmpeg = ""


def get():
    try:
        return bpy.context.preferences.addons[PKG].preferences
    except (KeyError, AttributeError):
        return _Defaults()
