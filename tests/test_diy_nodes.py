"""Run from the project folder with: python -m unittest discover tests"""
import asyncio
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy_stubs import PACK_DIR, Request, load

LIBRARY = os.path.join(PACK_DIR, "DIY-node-library")


class DIYTestCase(unittest.TestCase):
    def load(self, files=None):
        self.output = io.StringIO()
        with contextlib.redirect_stdout(self.output):
            return load("diy_nodes", files)

    def node(self, text, filename="test.txt"):
        """Returns (module, node class) for the text of one DIY file."""
        diy = self.load({filename: text})
        return diy, diy.NODE_CLASS_MAPPINGS[diy.get_class_name(filename)]

    def errors(self, text):
        return self.load().validate_text_content(text)[1]

    def call(self, diy, path, **data):
        with contextlib.redirect_stdout(io.StringIO()):
            return asyncio.run(diy.test_routes[path](Request(data)))

    def write(self, diy, filename, text):
        with open(os.path.join(diy.target_dir, filename), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, diy, filename):
        with open(os.path.join(diy.target_dir, filename), encoding="utf-8") as f:
            return f.read()


class BrokenHeaders(DIYTestCase):
    HEADERS = ["[]", "[A];[]", "[;]", "[=int]", "[];[B]"]

    def test_validator_gives_line_number(self):
        for header in self.HEADERS:
            with self.subTest(header):
                self.assertIn("Line 2: Empty column name.", self.errors(f"# comment\n{header}\na;b"))

    def test_other_nodes_still_load(self):
        files = {f"broken{i}.txt": f"{h}\na;b\n" for i, h in enumerate(self.HEADERS)}
        diy = self.load({**files, "good.txt": "[Style]\nOil\n"})
        for name in [*files, "good.txt", "example.txt"]:
            cls = diy.NODE_CLASS_MAPPINGS[diy.get_class_name(name)]
            cls.INPUT_TYPES()

    def test_a_file_that_fails_is_named_and_skipped(self):
        diy = self.load({"good.txt": "[Style]\nOil\n"})
        original = diy.create_dynamic_node
        # Force an error, to test the loop itself
        with open(os.path.join(PACK_DIR, "diy_nodes.py"), encoding="utf-8") as f:
            source = f.read()
        loop = source[source.rindex("for filename in list_diy_files():"):]

        def fail_on_good(name):
            if name == "good.txt":
                raise RuntimeError("broken on purpose")
            return original(name)
        scope = {**vars(diy), "create_dynamic_node": fail_on_good, "NODE_CLASS_MAPPINGS": {}, "NODE_DISPLAY_NAME_MAPPINGS": {}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(loop, scope)
        self.assertEqual(list(scope["NODE_CLASS_MAPPINGS"]), ["DIY_example_txt"])
        self.assertIn("'good.txt' was skipped: broken on purpose", out.getvalue())

    def test_values_stay_with_their_column(self):
        _, cls = self.node("[A];[];[C]\na;b;c\n")
        self.assertEqual(cls.RETURN_NAMES, ("A", "C"))
        self.assertEqual(cls().select_item(A="a"), ("a", "c"))


class Library(DIYTestCase):
    def test_all_files_are_valid_and_run(self):
        for name in sorted(os.listdir(LIBRARY)):
            with self.subTest(name), open(os.path.join(LIBRARY, name), encoding="utf-8") as f:
                text = f.read()
                diy, cls = self.node(text, name)
                self.assertEqual(diy.validate_text_content(text), (True, []))
                values = {key: spec[1]["default"] for key, spec in cls.INPUT_TYPES()["required"].items()}
                self.assertEqual(len(cls().select_item(**values)), len(cls.RETURN_NAMES))

    def test_image_sizes(self):
        with open(os.path.join(LIBRARY, "example.txt"), encoding="utf-8") as f:
            _, cls = self.node(f.read())
        result = dict(zip(cls.RETURN_NAMES, cls().select_item(**{"Resolution": "4K", "Prefered Samplers": "lcm", "Format": "PNG", "Boolean": "true"})))
        self.assertEqual((result["Width"], result["Height"], result["Ratio"]), (3840, 2160, 1.7778))
        self.assertEqual((result["sampler"], result["scheduler"]), ("lcm", "normal"))
        self.assertIs(result["Boolean"], True)

    def test_library_example_is_the_built_in_example(self):
        diy = self.load()
        with open(os.path.join(LIBRARY, "example.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), self.read(diy, "example.txt").strip())


class Values(DIYTestCase):
    def test_whole_numbers(self):
        convert = self.load().convert_value
        for text, expected in {"1920": 1920, "1,920": 1920, "1.920": 1920, "1.234.567": 1234567, "-1,920": -1920,
                               "7,5": 7, "0.500": 0, "1,234.567": 1234, "abc": 0, "": 0}.items():
            with self.subTest(text):
                self.assertEqual(convert(text, "INT"), expected)
        # A real decimal number is not text with a thousands separator
        self.assertEqual(convert(1.234, "INT"), 1)

    def test_decimal_numbers(self):
        convert = self.load().convert_value
        self.assertEqual(convert("1,920", "FLOAT"), 1.92)
        self.assertEqual(convert(1.5, "FLOAT"), 1.5)

    def test_defaults(self):
        _, cls = self.node("[I=int;default=5]\n[F=float;default=1,5]\n[B=bool;default=Yes]\n[S=string;default=Oil Paint]\n"
                           "[T=textbox;default=Some Text]\n[L;default=Two];[Extra;default=none]\nOne;1\nTwo\n")
        inputs = cls.INPUT_TYPES()["required"]
        self.assertEqual([inputs[k][1]["default"] for k in "IFBSTL"], [5, 1.5, True, "Oil Paint", "Some Text", "Two"])
        self.assertEqual(cls().select_item(L="Two")[-2:], ("Two", "none"))

    def test_default_is_checked(self):
        self.assertEqual(self.errors("[N=int;default=abc]"), ["Line 1: Default 'abc' is not a valid int."])
        self.assertEqual(self.errors("[N=bool;default=maybe]"), ["Line 1: Default 'maybe' is not a valid bool."])
        self.assertEqual(self.errors("[N;default=C]\nA\nB"), ["Line 1: Default 'C' is not in the list of 'N'."])
        self.assertEqual(self.errors("[N=int;default=5]\n[M;default=B]\nA\nB"), [])

    def test_edited_file_runs_again(self):
        diy, cls = self.node("[Size];[Width=int]\nA;100\n")
        before = cls.IS_CHANGED(Size="A")
        self.assertEqual(cls.IS_CHANGED(Size="A"), before)
        self.write(diy, "test.txt", "[Size];[Width=int]\nA;200\n")
        self.assertNotEqual(cls.IS_CHANGED(Size="A"), before)
        self.assertEqual(cls().select_item(Size="A"), ("A", 200))
        os.remove(os.path.join(diy.target_dir, "test.txt"))
        self.assertEqual(cls.IS_CHANGED(Size="A"), "file not found")


class Names(DIYTestCase):
    def test_same_column_name_in_two_sections(self):
        text = "[Style];[text]\ns1;first\n[Mood];[text]\nm1;second\n"
        _, cls = self.node(text)
        self.assertEqual(cls.RETURN_NAMES, ("Style", "text", "Mood", "text"))
        self.assertEqual(cls().select_item(Style="s1", Mood="m1"), ("s1", "first", "m1", "second"))
        self.assertEqual(self.errors(text), [])

    def test_unclear_name_in_concat(self):
        text = "[Style];[text]\ns1;first\n[Mood];[text]\nm1;second\n[concat=All];"
        message = "Line 5: 'text' in concat is defined more than once. Give each column its own name."
        self.assertEqual(self.errors(text + "[text]"), [message])
        self.assertEqual(self.errors(text + '{"_";[text]}'), [message])
        self.assertEqual(self.errors(text + '[Style];"[text]"'), [])
        # An existing file keeps using the last one
        _, cls = self.node(text + "[text]")
        self.assertEqual(cls().select_item(Style="s1", Mood="m1")[-1], "second")

    def test_concat(self):
        _, cls = self.node('[First]\n[Last]\n[concat=Full];[First];{"_";[Last]};"!"\n')
        self.assertEqual(cls().select_item(First="a", Last="b"), ("a", "b", "a_b!"))
        self.assertEqual(cls().select_item(First="a", Last=""), ("a", "", "a!"))

    def test_similar_filenames(self):
        files = {"My_File.txt": "[B]\ny\n", "My File.txt": "[A]\nx\n"}
        diy = self.load(files)
        self.assertEqual(diy.NODE_CLASS_MAPPINGS["DIY_My_File_txt"].RETURN_NAMES, ("A",))
        self.assertIn("would become the same node", self.output.getvalue())
        names = sorted(diy.NODE_CLASS_MAPPINGS)
        other = [n for n in names if n.startswith("DIY_My_File_txt_")]
        self.assertEqual(len(other), 1)
        self.assertEqual(diy.NODE_CLASS_MAPPINGS[other[0]].RETURN_NAMES, ("B",))
        self.assertEqual(diy.NODE_CLASS_MAPPINGS[other[0]]().select_item(B="y"), ("y",))
        self.assertEqual(sorted(self.load(files).NODE_CLASS_MAPPINGS), names)


class Control(DIYTestCase):
    def test_option(self):
        _, cls = self.node("[Style;control=true]\nOil\nInk\n[Mood]\nCalm\n")
        inputs = cls.INPUT_TYPES()["required"]
        self.assertEqual(inputs["Style"], (["Oil", "Ink"], {"default": "Oil", "control_after_generate": True, "control_prefix": "Style"}))
        self.assertEqual(inputs["Mood"], (["Calm"], {"default": "Calm"}))

    def test_only_for_lists(self):
        self.assertEqual(self.errors("[Style;control=true]\nOil"), [])
        self.assertEqual(self.errors("[Style;control=true]\n[Mood]\nCalm"),
                         ["Line 1: 'control' only works for a section with a list of items."])
        self.assertEqual(self.errors("[Style];[Text;control=true]\nOil;x"),
                         ["Line 1: 'control' only works on the first column of a section."])


class WriterNode(DIYTestCase):
    def test_running_never_writes(self):
        diy = self.load({"mine.txt": "[A]\nold\n"})
        for mode in ("overwrite", "append"):
            result = diy.DIYNodeWriter().process_file("mine.txt", "", "[A]\nnew", mode)
            self.assertEqual(result["ui"]["status"][0]["text"], "Not written: press Write File")
            self.assertEqual(result["result"], ("*",))
        self.assertEqual(self.read(diy, "mine.txt"), "[A]\nold\n")
        result = diy.DIYNodeWriter().process_file("mine.txt", "", "", "populate")
        self.assertEqual(result, {"ui": {"text": ["[A]\nold\n"]}, "result": ("*",)})

    def test_button(self):
        diy = self.load({"mine.txt": "[A]\nold\n"})
        save = lambda **data: self.call(diy, "/imgnr/diy/save", **data)
        self.assertFalse(save(filename="mine.txt", content="[A]\nnew", mode="populate")["success"])
        self.assertFalse(save(filename="mine.txt", content="new", mode="append")["needs_restart"])
        self.assertEqual(self.read(diy, "mine.txt"), "[A]\nold\nnew")
        self.assertTrue(save(filename="mine.txt", content="[A];[B]\nnew;b", mode="overwrite")["needs_restart"])
        self.assertIn("Line 1", save(filename="mine.txt", content="[]", mode="overwrite")["message"])

    def test_new_file_becomes_a_node(self):
        diy = self.load({"My_File.txt": "[A]\nx\n"})
        result = self.call(diy, "/imgnr/diy/save", filename="fresh", content="[A]\nx", mode="populate")
        self.assertTrue(result["loaded"])
        self.assertEqual(diy.nodes.NODE_CLASS_MAPPINGS["DIY_fresh_txt"]().select_item(A="x"), ("x",))
        self.assertEqual(diy.nodes.NODE_DISPLAY_NAME_MAPPINGS["DIY_fresh_txt"], "DIY: fresh (IMGNR)")
        result = self.call(diy, "/imgnr/diy/save", filename="My File", content="[A]\nx", mode="populate")
        self.assertIn("would become the same node", result["message"])
        self.assertFalse(os.path.exists(os.path.join(diy.target_dir, "My File.txt")))

    def test_files_copied_by_hand(self):
        diy = self.load({"My_File.txt": "[A]\nx\n"})
        self.write(diy, "copied.txt", "[A]\nx\n")
        self.write(diy, "My File.txt", "[A]\nx\n")
        result = self.call(diy, "/imgnr/diy/load_new")
        self.assertEqual(result["added"], ["copied.txt"])
        self.assertEqual(result["errors"], ["My File.txt: almost the same name as My_File.txt. Rename one of them."])
        self.assertEqual(list(diy.nodes.NODE_CLASS_MAPPINGS), ["DIY_copied_txt"])


class Resolve(DIYTestCase):
    """The route that gives Save Now the current output of a linked DIY node."""
    def setUp(self):
        self.diy, _ = self.node('[Style];[Code]\nOil;o\nInk;i\n[Name]\n[concat=File];[Code];"_";[Name]\n')

    def resolve(self, class_name="DIY_test_txt", **values):
        return self.call(self.diy, "/imgnr/diy/resolve", class_name=class_name, values=values)

    def test_same_as_a_run(self):
        self.assertEqual(self.resolve(Style="Ink", Name="cat"),
                         {"success": True, "outputs": ["Ink", "i", "cat", "i_cat"]})

    def test_errors(self):
        self.assertIn("Unknown DIY node", self.resolve("KSampler")["message"])
        self.assertIn("No value for 'Name'", self.resolve(Style="Ink")["message"])
        self.assertIn("not in the list", self.resolve(Style="Gone", Name="cat")["message"])


if __name__ == "__main__":
    unittest.main()
