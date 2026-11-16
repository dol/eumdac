import re
from eumdac import __version__ as v

# strip pre/dev/release suffixes: "4.0.0.dev0" / "4.0.0rc1" / "4.0.0-beta.2" -> "4.0.0"
dotversion = re.split(r"[.\-]?(?:dev|rc|a|b)\d*", v)[0]
parts = [int(p) for p in dotversion.split(".")] + [0]

m = re.search(r"\.dev(\d+)", v)
dev_num = m.group(1) if m else "0"
parts = [int(p) for p in dotversion.split(".")]
parts += [0] * (3 - len(parts))
commaversion = ", ".join(map(str, parts)) + f", {dev_num}"

winVersionFile = open("eumdac-win-version.py", "r")
data = winVersionFile.read()
data = data.replace("@@VERSION@@", dotversion)
data = data.replace("@@COMMAVERSION@@", commaversion)
winVersionFile.close()

output = open("eumdac-win-version.py", "w")
output.write(data)
output.close()
