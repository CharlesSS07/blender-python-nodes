import inspect
import traceback
from inspect import trace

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

class PythonFunctionNode(nodes.PythonNode):
    # === Basics ===
    # Description string
    '''Load Image Data'''
    # Optional identifier string. If not explicitly defined, the python class name is used.
    bl_idname = 'PythonFunctionNode'
    # Label for nice name display
    bl_label = "Function"

    text: bpy.props.PointerProperty(
        type=bpy.types.Text,
        name="Active Text Editor",
        update=lambda s,c:s.reload_sockets()
    )

    status: bpy.props.EnumProperty(
        name="status",
        items=(
            ('ERROR',       "Error", ""),
            ('EVALUATED',   "Evaluated", ""),
            ('UNEVALUATED', "Not Evaluated", ""),
        )
    )

    def draw_buttons(self, context, layout):

        if self.status=='ERROR':
            layout.label(text="Error", icon='ERROR')
        elif self.status == 'EVALUATED':
            layout.label(text="Passed", icon='RADIOBUT_ON')
        elif self.status == 'UNEVALUATED':
            layout.label(text="Not Evaluated", icon='RADIOBUT_OFF')
        else:
            layout.label(text="Unknown State", icon='QUESTION')

        # layout.separator()

        row = layout.row(align=True)
        row.template_ID(
            self,
            "text",
            new="text.new", # should be replaced with something that creates new file "Node.xxx.py", not "Text"
            unlink="text.unlink",
            open="text.open"
        )


    def init(self, context):
        super().init(context)
        self.status = 'UNEVALUATED'
        self.width *= 2
        self.kernel = None

    def run(self):

        posargs = [
            input
            for input in self.inputs if
            input.bl_idname == pynodes.PyObjectVarArgSocket.bl_idname or
            input.bl_idname == pynodes.PyObjectSocket.bl_idname
        ]
        kwargs = [
            input
            for input in self.inputs if input.bl_idname == pynodes.PyObjectKwArgSocket.bl_idname
        ]

        # get the values
        posvals = [
            self.get_input(input.name)
            for input in posargs if not input.is_empty()
        ]

        kwdict = dict({
            input.name: self.get_input(input.name)
            for input in kwargs if not input.is_empty()
        })

        # pass inputs to the function and run it
        # print(posvals)
        # print(kwdict)
        output = self.kernel(*posvals, **kwdict)  # TODO: should this be ran in a scope somehow?

        # send the output of the function to the output socket
        self.set_output(self.outputs.keys()[0], output)

    def update(self):
        print('node updated')

    def mark_dirty(self):
        super().mark_dirty()
        self.status = 'UNEVALUATED'

    def reload_sockets(self):
        self.inputs.clear()
        self.outputs.clear()

        try:
            # print(self.text)
            # print(self.text.as_string())
            scope = {}
            exec(self.text.as_string(), scope)
            self.kernel = [ scope[si] for si in scope if callable(scope[si]) and not inspect.isbuiltin(scope[si])][-1]
            print(self.kernel)
            sig = inspect.signature(self.kernel)

            # stupid way of doing things but should work enough for now. (does not support typed well)
            for i, arg in enumerate(sig.__str__()[1:-1].split(',')):
                if '/' in arg:
                    continue

                if '=' in arg:
                    key, value = arg.split('=')
                    self.inputs.new(pynodes.PyObjectKwArgSocket.bl_idname, key.strip() )
                    self.inputs[key.strip()].set_default(value.strip())
                elif arg.strip() == '...' or arg.strip().startswith('*'):
                    self.inputs.new(pynodes.PyObjectVarArgSocket.bl_idname, '*arg')
                else:
                    self.inputs.new(pynodes.PyObjectSocket.bl_idname, arg.strip())

            self.outputs.new(pynodes.PyObjectSocket.bl_idname, str(type(sig.return_annotation)))

            self.status = 'EVALUATED'
        except Exception as e:
            self.status = 'ERROR'
            traceback.print_exc()





from pynodes import registry
registry.registerNodeType(PythonFunctionNode)
