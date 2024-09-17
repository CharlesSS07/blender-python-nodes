import pynodes
from pynodes import nodes
import numpy as np
import bpy
import pynodes.registry

default_function = '''

# function name translates to node name
def multiply(a, b): # use typing to indicate what kind of input sockets to display
    return a * b # return is output socket

'''

class GetTextEditorInWindow(bpy.types.Operator):
    bl_idname = "node.get_text_editor_in_window"
    bl_label = "Get Text Editor in Window"
    bl_property = "active_text_editor"

    # def execute(self, context):
    #     text_editors = [a.type == 'TEXT_EDITOR' for a in context.screen.areas]
    #     if len(text_editors) == 0:
    #         self.report({"WARNING"}, "Open a text editor to edit node text.")
    #         raise Exception("No text editor found!")
    #
    #     return text_editors[0] # or the one which already has a node opened in it

    def invoke(self, context, event):
        text_editors = [a.type == 'TEXT_EDITOR' for a in context.screen.areas]
        if len(text_editors) == 0:
            self.report({"WARNING"}, "Open a text editor to edit node text.")
            return {'CANCELLED'}
        bpy.context.active_text_editor = text_editors[0]

pynodes.registry.node_classes.append(GetTextEditorInWindow)

class PythonFunctionNode(nodes.PythonNode):
    # === Basics ===
    # Description string
    '''Load Image Data'''
    # Optional identifier string. If not explicitly defined, the python class name is used.
    bl_idname = 'PythonFunctionNode'
    # Label for nice name display
    bl_label = "Python"

    function_filehandle: bpy.props.StringProperty(
        name='File Name',
        default=default_function,
        subtype='FILE_PATH',
        update=lambda s, c: s.update()
    )

    function_code: bpy.props.StringProperty(
        name='Function Code',
        default=default_function,
        update=lambda s, c: s.update()
    )

    def draw_buttons(self, context, layout):
        layout.prop(self, "function_filehandle", text='')

        row = layout.row(align=True)

        text_editor = bpy.ops.node.get_text_editor_in_window()
        for s in text_editor.spaces:
            if s.type == 'TEXT_EDITOR':
                st = s
                break

        row.template_ID(st, "text", new="text.new",
                        unlink="text.unlink", open="text.open")

    def init(self, context):
        super().init(context)
        self.outputs.new(pynodes.PyObjectSocket.bl_idname, "Random Matrix")

    def run(self):


        self.set_output("Random Matrix", r)

    def update(self):
        print('node updated')

    def get_or_create_python_function_node_text_editor():
        text_filehandle_name = f'Python Node Function: {bl_idname}'
        if bpy.data.texts.get(text_filehandle_name) == None:
            bpy.data.texts.new(text_filehandle_name)
        return bpy.data.texts.get(text_filehandle_name)

    def set_function_editor_text(self):
        self.get_or_create_python_function_node_text_editor().from_string(self.function_code)



from pynodes import registry
registry.registerNodeType(PythonFunctionNode)
