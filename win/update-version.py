import re
from eumdac import __version__ as v

# Windows File Versions are MM.mm.pp.??, remove any .dev, -dev or -rc suffix
regex = re.compile('[0-9]+\\.[0-9]+\\.[0-9]+')
dotversion = regex.match(v)[0]
commaversion = dotversion.replace(".", ", ") + ", 0"

winVersionFile = open("eumdac-win-version.py", "r")
data = winVersionFile.read()
data = data.replace("@@VERSION@@", dotversion)
data = data.replace("@@COMMAVERSION@@", commaversion)
winVersionFile.close()

output = open("eumdac-win-version.py", "w")
output.write(data)
output.close()
