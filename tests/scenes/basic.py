TITLE = "Basic"


def build(tree, ctx):
    def cell(code, x, y, kernel="", w=520, md=False):
        n = tree.nodes.new("PNCellNode")
        n.code = code
        n.kernel = kernel
        n.location = (x, y)
        n.width = w
        if md:
            n.cell_type = "MARKDOWN"
        return n

    cell("# Notes\n\nThis canvas mixes **code**, `outputs` and media.\n\n- item one\n- item two", -600, 300, md=True)
    a = cell("# numbers\nimport numpy as np\nx = np.linspace(0, 1, 5)\nprint('hello', x.shape)\nx ** 2", 0, 300)
    a.out_name = "x"
    cell("import pandas as pd\ndf = pd.DataFrame({'a': range(4), 'b': [0.5, 1.25, 2.0, 9.75], 'name': list('wxyz')})\ndf",
         0, -50)
    cell("import matplotlib.pyplot as plt\nfig, ax = plt.subplots(figsize=(5, 3))\nax.plot([1, 3, 2, 5])\nplt.show()",
         600, 300)
    cell("def boom():\n    return 1 / 0\nboom()", 600, -200)
