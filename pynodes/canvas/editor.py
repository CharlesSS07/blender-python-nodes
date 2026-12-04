"""In-node code editor (modal operator).

Double-click a cell (or press Enter on it) to edit. Shift+Enter runs and leaves,
Ctrl/Cmd+Enter runs and stays, Alt+Enter runs and adds a cell below, Esc leaves.
Navigation (pan, zoom, scroll) keeps working while editing.
"""

import re
import sys
import time

import bpy

MAC = sys.platform == "darwin"
NAV_EVENTS = {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE", "TRACKPADPAN",
              "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM", "NDOF_MOTION", "TIMER", "TIMER_REPORT",
              "WINDOW_DEACTIVATE", "NONE", "INBETWEEN_MOUSEMOVE"}
PASS_MOD_KEYS = {"S", "O", "Q", "N", "W", "P", "F", "H", "M", "COMMA"}  # with Cmd/Ctrl: leave to Blender


class EditState:
    def __init__(self):
        self.tree = ""
        self.uid = ""
        self.lines = [""]
        self.line = 0
        self.col = 0
        self.anchor = None
        self.pref_col = None
        self.undo = []
        self.redo = []
        self.last_kind = None
        self.last_time = 0.0
        self.active = False
        self.dragging = False

    # ------------------------------------------------------------ lifecycle
    def begin(self, node):
        self.tree = node.id_data.name
        self.uid = node.uid
        self.lines = node.code.replace("\t", "    ").split("\n")
        self.line = len(self.lines) - 1
        self.col = len(self.lines[-1])
        self.anchor = None
        self.pref_col = None
        self.undo, self.redo = [], []
        self.last_kind = None
        self.active = True
        self.dragging = False

    def end(self):
        self.active = False
        self.uid = ""
        self.dragging = False

    def text(self):
        return "\n".join(self.lines)

    # ------------------------------------------------------------ positions
    def pos(self):
        return self.line, self.col

    def clamp(self):
        self.line = max(0, min(self.line, len(self.lines) - 1))
        self.col = max(0, min(self.col, len(self.lines[self.line])))

    def sel_range(self):
        if self.anchor is None or self.anchor == (self.line, self.col):
            return None
        a, b = self.anchor, (self.line, self.col)
        return (a, b) if a <= b else (b, a)

    def selection_line_ranges(self):
        r = self.sel_range()
        if r is None:
            return []
        (l0, c0), (l1, c1) = r
        out = []
        for ln in range(l0, l1 + 1):
            s = c0 if ln == l0 else 0
            e = c1 if ln == l1 else len(self.lines[ln])
            out.append((ln, s, ln != l1, e))
        return out

    def selected_text(self):
        r = self.sel_range()
        if r is None:
            return ""
        (l0, c0), (l1, c1) = r
        if l0 == l1:
            return self.lines[l0][c0:c1]
        parts = [self.lines[l0][c0:]] + self.lines[l0 + 1:l1] + [self.lines[l1][:c1]]
        return "\n".join(parts)

    def caret_visible(self):
        return True

    # ------------------------------------------------------------ editing
    def snapshot(self, kind):
        now = time.time()
        if kind == "type" and self.last_kind == "type" and now - self.last_time < 1.5:
            self.last_time = now
            return
        self.undo.append((list(self.lines), self.line, self.col))
        if len(self.undo) > 300:
            self.undo.pop(0)
        self.redo.clear()
        self.last_kind = kind
        self.last_time = now

    def do_undo(self):
        if self.undo:
            self.redo.append((list(self.lines), self.line, self.col))
            self.lines, self.line, self.col = self.undo.pop()
            self.anchor = None
            self.last_kind = None

    def do_redo(self):
        if self.redo:
            self.undo.append((list(self.lines), self.line, self.col))
            self.lines, self.line, self.col = self.redo.pop()
            self.anchor = None
            self.last_kind = None

    def delete_selection(self):
        r = self.sel_range()
        if r is None:
            self.anchor = None
            return False
        (l0, c0), (l1, c1) = r
        self.lines[l0:l1 + 1] = [self.lines[l0][:c0] + self.lines[l1][c1:]]
        self.line, self.col = l0, c0
        self.anchor = None
        return True

    def insert(self, text):
        self.delete_selection()
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        cur = self.lines[self.line]
        before, after = cur[:self.col], cur[self.col:]
        parts = text.split("\n")
        if len(parts) == 1:
            self.lines[self.line] = before + text + after
            self.col += len(text)
        else:
            new = [before + parts[0]] + parts[1:-1] + [parts[-1] + after]
            self.lines[self.line:self.line + 1] = new
            self.line += len(parts) - 1
            self.col = len(parts[-1])
        self.pref_col = None

    def newline(self):
        self.delete_selection()
        cur = self.lines[self.line]
        indent = re.match(r"\s*", cur).group(0)
        before = cur[:self.col].rstrip()
        if before.endswith(":"):
            indent += "    "
        elif before.split() and before.split()[0] in ("return", "pass", "break", "continue", "raise"):
            indent = indent[:-4] if indent.endswith("    ") else indent
        self.insert("\n" + indent)

    def backspace(self):
        if self.delete_selection():
            return
        if self.col == 0:
            if self.line > 0:
                prev = self.lines[self.line - 1]
                self.lines[self.line - 1:self.line + 1] = [prev + self.lines[self.line]]
                self.line -= 1
                self.col = len(prev)
            return
        cur = self.lines[self.line]
        head = cur[:self.col]
        n = 1
        if head and head.strip() == "" and len(head) % 4 == 0:
            n = 4
        self.lines[self.line] = cur[:self.col - n] + cur[self.col:]
        self.col -= n

    def delete(self):
        if self.delete_selection():
            return
        cur = self.lines[self.line]
        if self.col < len(cur):
            self.lines[self.line] = cur[:self.col] + cur[self.col + 1:]
        elif self.line < len(self.lines) - 1:
            self.lines[self.line:self.line + 2] = [cur + self.lines[self.line + 1]]

    def sel_lines(self):
        r = self.sel_range()
        if r is None:
            return self.line, self.line
        (l0, _), (l1, c1) = r
        if c1 == 0 and l1 > l0:
            l1 -= 1
        return l0, l1

    def indent(self, dedent=False):
        if self.sel_range() is None and not dedent:
            self.insert(" " * (4 - self.col % 4))
            return
        l0, l1 = self.sel_lines()
        for ln in range(l0, l1 + 1):
            s = self.lines[ln]
            if dedent:
                n = len(s) - len(s.lstrip(" "))
                rm = min(4, n)
                self.lines[ln] = s[rm:]
                if ln == self.line:
                    self.col = max(0, self.col - rm)
                if self.anchor and ln == self.anchor[0]:
                    self.anchor = (ln, max(0, self.anchor[1] - rm))
            else:
                self.lines[ln] = "    " + s
                if ln == self.line:
                    self.col += 4
                if self.anchor and ln == self.anchor[0]:
                    self.anchor = (ln, self.anchor[1] + 4)

    def toggle_comment(self):
        l0, l1 = self.sel_lines()
        rows = [ln for ln in range(l0, l1 + 1) if self.lines[ln].strip()]
        if not rows:
            return
        all_commented = all(self.lines[ln].lstrip().startswith("#") for ln in rows)
        ind = min(len(self.lines[ln]) - len(self.lines[ln].lstrip()) for ln in rows)
        for ln in rows:
            s = self.lines[ln]
            if all_commented:
                i = s.index("#")
                rm = 2 if s[i:i + 2] == "# " else 1
                self.lines[ln] = s[:i] + s[i + rm:]
                if ln == self.line:
                    self.col = max(i, self.col - rm)
            else:
                self.lines[ln] = s[:ind] + "# " + s[ind:]
                if ln == self.line and self.col >= ind:
                    self.col += 2

    # ------------------------------------------------------------ motion
    def move(self, dl=0, dc=0, extend=False, word=False, home=False, end=False, doc=None):
        if extend and self.anchor is None:
            self.anchor = (self.line, self.col)
        elif not extend:
            r = self.sel_range()
            if r is not None and (dc or dl) and not word:
                # collapse selection toward the direction of motion
                (l0, c0), (l1, c1) = r
                self.anchor = None
                if dc < 0 or dl < 0:
                    self.line, self.col = l0, c0
                else:
                    self.line, self.col = l1, c1
                if dc:
                    return
            self.anchor = None
        if doc == "start":
            self.line, self.col = 0, 0
        elif doc == "end":
            self.line = len(self.lines) - 1
            self.col = len(self.lines[-1])
        elif home:
            cur = self.lines[self.line]
            ind = len(cur) - len(cur.lstrip())
            self.col = 0 if self.col == ind else ind
        elif end:
            self.col = len(self.lines[self.line])
        elif dl:
            if self.pref_col is None:
                self.pref_col = self.col
            self.line = max(0, min(len(self.lines) - 1, self.line + dl))
            self.col = min(self.pref_col, len(self.lines[self.line]))
            return
        elif word:
            self._word(dc)
        elif dc:
            if dc < 0:
                if self.col > 0:
                    self.col -= 1
                elif self.line > 0:
                    self.line -= 1
                    self.col = len(self.lines[self.line])
            else:
                if self.col < len(self.lines[self.line]):
                    self.col += 1
                elif self.line < len(self.lines) - 1:
                    self.line += 1
                    self.col = 0
        self.pref_col = None

    @staticmethod
    def _cls(ch):
        if ch.isspace():
            return 0
        return 1 if (ch.isalnum() or ch == "_") else 2

    def _word(self, d):
        """Move over whitespace, then over one run of word characters or of punctuation."""
        cur = self.lines[self.line]
        if d < 0:
            if self.col == 0:
                return self.move(dc=-1, extend=self.anchor is not None)
            i = self.col
            while i > 0 and cur[i - 1].isspace():
                i -= 1
            if i > 0:
                c = self._cls(cur[i - 1])
                while i > 0 and self._cls(cur[i - 1]) == c:
                    i -= 1
            self.col = i
        else:
            if self.col >= len(cur):
                return self.move(dc=1, extend=self.anchor is not None)
            i = self.col
            while i < len(cur) and cur[i].isspace():
                i += 1
            if i < len(cur):
                c = self._cls(cur[i])
                while i < len(cur) and self._cls(cur[i]) == c:
                    i += 1
            self.col = i

    def select_word(self):
        cur = self.lines[self.line]
        i = j = min(self.col, len(cur))
        while i > 0 and (cur[i - 1].isalnum() or cur[i - 1] == "_"):
            i -= 1
        while j < len(cur) and (cur[j].isalnum() or cur[j] == "_"):
            j += 1
        self.anchor = (self.line, i)
        self.col = j


STATE = EditState()


def is_editing(node):
    return STATE.active and STATE.uid == getattr(node, "uid", None) and node.id_data.name == STATE.tree


def stop_if_editing(node):
    if is_editing(node):
        STATE.end()


def _find_node():
    from ..kernels import runtime

    return runtime.find_cell(runtime.find_tree(STATE.tree), STATE.uid)


class PN_OT_edit_cell(bpy.types.Operator):
    """Edit the cell's code in place"""
    bl_idname = "pynodes.edit_cell"
    bl_label = "Edit Cell"
    bl_options = {"REGISTER"}

    uid: bpy.props.StringProperty(options={"SKIP_SAVE"})
    place_cursor: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        sp = context.space_data
        return sp is not None and sp.type == "NODE_EDITOR" and getattr(sp, "tree_type", "") == "PNCanvasTree"

    def invoke(self, context, event):
        tree = context.space_data.edit_tree
        node = None
        if self.uid:
            node = next((n for n in tree.nodes if n.bl_idname == "PNCellNode" and n.uid == self.uid), None)
        if node is None:
            node = tree.nodes.active
        if node is None or node.bl_idname != "PNCellNode":
            return {"PASS_THROUGH"}
        if STATE.active:
            self._commit(context)
        STATE.begin(node)
        for n in tree.nodes:
            n.select = n == node
        tree.nodes.active = node
        if self.place_cursor:
            from . import draw

            STATE.line, STATE.col = draw.code_position(context, node, event.mouse_region_x, event.mouse_region_y)
            STATE.clamp()
        self._uid = node.uid
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    # -------------------------------------------------------------- helpers
    def _commit(self, context):
        node = _find_node()
        if node is not None:
            text = STATE.text()
            if node.code != text:
                node.code = text

    def _finish(self, context):
        self._commit(context)
        STATE.end()
        if context.area:
            context.area.tag_redraw()
        return {"FINISHED"}

    def _run(self, context, mode):
        node = _find_node()
        if node is None:
            return
        self._commit(context)
        if node.cell_type == "CODE":
            from ..kernels import runtime

            try:
                runtime.run_cells(node.id_data, [node.uid])
            except runtime.KernelFailed as e:
                self.report({"ERROR"}, str(e))

    # -------------------------------------------------------------- modal
    def modal(self, context, event):
        if not STATE.active or STATE.uid != getattr(self, "_uid", None):
            return {"FINISHED"}
        node = _find_node()
        if node is None or context.space_data is None or context.space_data.type != "NODE_EDITOR":
            STATE.end()
            return {"FINISHED"}
        et, ev = event.type, event.value
        if et in NAV_EVENTS:
            return {"PASS_THROUGH"}
        if et == "MOUSEMOVE":
            if STATE.dragging:
                from . import draw

                STATE.line, STATE.col = draw.code_position(context, node, event.mouse_region_x,
                                                           event.mouse_region_y)
                STATE.clamp()
                context.area.tag_redraw()
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        if et == "LEFTMOUSE":
            if ev == "RELEASE":
                STATE.dragging = False
                return {"RUNNING_MODAL"} if self._inside(context, event, node) else {"PASS_THROUGH"}
            if not self._inside(context, event, node):
                self._finish(context)
                return {"PASS_THROUGH"}
            from . import draw

            if ev == "DOUBLE_CLICK":
                STATE.line, STATE.col = draw.code_position(context, node, event.mouse_region_x,
                                                           event.mouse_region_y)
                STATE.clamp()
                STATE.select_word()
            elif ev == "PRESS":
                if event.shift and STATE.anchor is None:
                    STATE.anchor = (STATE.line, STATE.col)
                elif not event.shift:
                    STATE.anchor = None
                STATE.line, STATE.col = draw.code_position(context, node, event.mouse_region_x,
                                                           event.mouse_region_y)
                STATE.clamp()
                if not event.shift:
                    STATE.anchor = (STATE.line, STATE.col)
                STATE.dragging = True
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if et in ("RIGHTMOUSE", "BUTTON4MOUSE", "BUTTON5MOUSE"):
            return {"PASS_THROUGH"}
        if ev not in ("PRESS",) and et != "TEXTINPUT":
            return {"RUNNING_MODAL"} if ev == "RELEASE" else {"PASS_THROUGH"}
        return self._key(context, event, node)

    def _inside(self, context, event, node):
        from . import draw

        n, kind, _ = draw.hit_test(context, event.mouse_region_x, event.mouse_region_y)
        return n is not None and n.as_pointer() == node.as_pointer() and kind == "CODE"

    def _key(self, context, event, node):
        st = STATE
        et = event.type
        mod = event.oskey if MAC else event.ctrl
        word_mod = event.alt if MAC else event.ctrl
        shift = event.shift
        changed = False
        handled = True

        if et == "ESC":
            return self._finish(context)
        if et in ("RET", "NUMPAD_ENTER"):
            if shift and not mod:
                self._run(context, "leave")
                return self._finish(context)
            if mod or event.ctrl:
                self._run(context, "stay")
                return {"RUNNING_MODAL"}
            if event.alt:
                self._run(context, "new")
                self._finish(context)
                bpy.ops.pynodes.add_cell_below("INVOKE_DEFAULT", uid=node.uid)
                return {"FINISHED"}
            st.snapshot("newline")
            st.newline()
            changed = True
        elif et == "BACK_SPACE":
            st.snapshot("delete")
            if word_mod and st.sel_range() is None:
                st.anchor = (st.line, st.col)
                st._word(-1)
                st.delete_selection()
            else:
                st.backspace()
            changed = True
        elif et == "DEL":
            st.snapshot("delete")
            st.delete()
            changed = True
        elif et == "TAB":
            st.snapshot("indent")
            st.indent(dedent=shift)
            changed = True
        elif et == "LEFT_ARROW":
            if mod and MAC:
                st.move(home=True, extend=shift)
            else:
                st.move(dc=-1, extend=shift, word=word_mod)
        elif et == "RIGHT_ARROW":
            if mod and MAC:
                st.move(end=True, extend=shift)
            else:
                st.move(dc=1, extend=shift, word=word_mod)
        elif et == "UP_ARROW":
            st.move(doc="start", extend=shift) if mod else st.move(dl=-1, extend=shift)
        elif et == "DOWN_ARROW":
            st.move(doc="end", extend=shift) if mod else st.move(dl=1, extend=shift)
        elif et == "HOME":
            st.move(home=True, extend=shift)
        elif et == "END":
            st.move(end=True, extend=shift)
        elif et == "PAGE_UP":
            st.move(dl=-20, extend=shift)
        elif et == "PAGE_DOWN":
            st.move(dl=20, extend=shift)
        elif mod and et == "A":
            st.anchor = (0, 0)
            st.line = len(st.lines) - 1
            st.col = len(st.lines[-1])
        elif mod and et == "C":
            if st.sel_range():
                context.window_manager.clipboard = st.selected_text()
            else:
                context.window_manager.clipboard = st.lines[st.line] + "\n"
        elif mod and et == "X":
            st.snapshot("cut")
            if st.sel_range():
                context.window_manager.clipboard = st.selected_text()
                st.delete_selection()
            else:
                context.window_manager.clipboard = st.lines[st.line] + "\n"
                if len(st.lines) > 1:
                    del st.lines[st.line]
                else:
                    st.lines[0] = ""
                st.clamp()
            changed = True
        elif mod and et == "V":
            st.snapshot("paste")
            st.insert(context.window_manager.clipboard)
            changed = True
        elif mod and et == "Z":
            st.do_redo() if shift else st.do_undo()
            changed = True
        elif mod and et == "Y":
            st.do_redo()
            changed = True
        elif mod and et == "SLASH":
            st.snapshot("comment")
            st.toggle_comment()
            changed = True
        elif mod and et == "D":
            # duplicate line
            st.snapshot("dup")
            st.lines.insert(st.line + 1, st.lines[st.line])
            st.line += 1
            changed = True
        elif (mod or event.ctrl) and et in PASS_MOD_KEYS:
            self._commit(context)
            return {"PASS_THROUGH"}
        elif event.unicode and not mod and not (event.ctrl and not event.alt) and event.unicode.isprintable():
            st.snapshot("type")
            st.insert(event.unicode)
            changed = True
        elif et.startswith("F") and et[1:].isdigit():
            return {"PASS_THROUGH"}
        else:
            handled = event.unicode != "" or et in ("LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL",
                                                     "LEFT_ALT", "RIGHT_ALT", "OSKEY")
        st.clamp()
        if changed:
            self._commit(context)
        context.area.tag_redraw()
        return {"RUNNING_MODAL"} if handled else {"RUNNING_MODAL"}


classes = (PN_OT_edit_cell,)
