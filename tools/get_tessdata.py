"""Download the English Tesseract data (Apache 2.0, about 23 MB) into resources/tessdata/ if it is missing."""
import os
import sys
import urllib.request

URL = "https://github.com/tesseract-ocr/tessdata/raw/main/eng.traineddata"
DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "tessdata", "eng.traineddata")


def main():
    if not os.path.exists(DEST) or os.path.getsize(DEST) < 1_000_000:
        os.makedirs(os.path.dirname(DEST), exist_ok=True)
        tmp = DEST + ".tmp"
        urllib.request.urlretrieve(URL, tmp)
        if os.path.getsize(tmp) < 1_000_000:  # an error page, not the data
            os.remove(tmp)
            sys.exit("Download failed: file is too small. Check your internet connection and try again.")
        os.replace(tmp, DEST)
    print(f"{DEST}: {os.path.getsize(DEST):,} bytes")


if __name__ == "__main__":
    main()
