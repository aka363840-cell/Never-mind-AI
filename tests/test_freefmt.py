from datetime import date

from utils import freefmt as F


def test_ip_domain_pin_ifsc():
    ip = F.ip_text({"success": True, "ip": "8.8.8.8", "type": "IPv4", "city": "Mountain View", "region": "California", "country": "United States",
                    "flag": {"emoji": "🇺🇸"}, "connection": {"isp": "Google LLC", "asn": 15169}, "timezone": {"id": "America/Los_Angeles", "utc": "-08:00"},
                    "latitude": 37.4, "longitude": -122.1})
    assert "8.8.8.8" in ip and "Google LLC" in ip and "AS15169" in ip and "maps.google.com" in ip
    assert F.ip_text({"success": False}) is None and F.ip_text(None) is None
    dm = F.domain_text({"ldhName": "EXAMPLE.COM", "status": ["active"], "events": [{"eventAction": "registration", "eventDate": "1995-08-14T04:00:00Z"},
                                                                                       {"eventAction": "expiration", "eventDate": "2026-08-13T04:00:00Z"}],
                        "nameservers": [{"ldhName": "A.IANA-SERVERS.NET"}]})
    assert "example.com" in dm and "1995-08-14" in dm and "2026-08-13" in dm and "a.iana-servers.net" in dm
    pc = F.pincode_text([{"Status": "Success", "PostOffice": [{"Name": "Connaught Place", "District": "Central Delhi", "State": "Delhi", "Circle": "Delhi", "Region": "Delhi",
                                                                "Division": "New Delhi Central", "BranchType": "Sub Post Office", "DeliveryStatus": "Delivery", "Pincode": "110001"}]}])
    assert "Central Delhi" in pc and "Connaught Place" in pc and F.pincode_text([{"Status": "Error", "PostOffice": None}]) is None
    fs = F.ifsc_text({"IFSC": "SBIN0000691", "BANK": "State Bank of India", "BRANCH": "X", "ADDRESS": "Road <1>", "CITY": "C", "DISTRICT": "D", "STATE": "S", "UPI": True, "NEFT": True, "RTGS": False})
    assert "State Bank of India" in fs and "Road &lt;1&gt;" in fs and "UPI, NEFT" in fs and F.ifsc_text("Not Found") is None


def test_holidays_color_tv_cocktail_iss_syn():
    rows = [{"date": "2026-01-26", "name": "Republic Day", "localName": "Republic Day"}, {"date": "2026-12-25", "name": "Christmas Day", "localName": "Christmas"},
            {"date": "2026-12-19", "name": "Goa Liberation Day", "localName": "Goa"}]
    t = F.holidays_text(rows, "in", date(2026, 12, 19))
    assert "Goa Liberation" in t and "Christmas Day / Christmas" in t and "Republic" not in t
    assert F.holidays_text(rows, "in", date(2027, 1, 1)) is None
    assert F.parse_hex("#F53") == "ff5533" and F.parse_hex("ff5733") == "ff5733" and F.parse_hex("xyz") is None and F.parse_hex("") is None
    assert "RGB: 255, 87, 51" in F.color_text("ff5733", {"name": {"value": "Red Orange"}, "hsl": {"value": "hsl(11,100%,60%)"}})
    tv = F.tv_text({"name": "Lost", "premiered": "2004-09-22", "rating": {"average": 8.1}, "genres": ["Drama"], "network": {"name": "ABC"}, "status": "Ended", "summary": "<p>Plane <b>crash</b>.</p>"})
    assert "Lost" in tv and "(2004)" in tv and "8.1/10" in tv and "Plane crash." in tv and "<p>" not in tv and F.tv_text({}) is None
    ck = F.cocktail_text({"drinks": [{"strDrink": "Margarita", "strCategory": "Ordinary", "strAlcoholic": "Alcoholic", "strGlass": "Cocktail glass",
                                      "strIngredient1": "Tequila", "strMeasure1": "1 1/2 oz ", "strIngredient2": "Lime juice", "strMeasure2": "1 oz", "strInstructions": "Shake."}]})
    assert "Margarita" in ck and "1 1/2 oz Tequila" in ck and "Shake." in ck and F.cocktail_text({"drinks": None}) is None
    assert "400" in F.iss_text({"latitude": 10.0, "longitude": 20.0, "altitude": 400.2, "velocity": 27600.0, "visibility": "daylight"}) and F.iss_text({}) is None
    sy = F.synonym_text("happy", [{"word": "glad"}, {"word": "joyful"}], [{"word": "sad"}])
    assert "glad, joyful" in sy and "sad" in sy and F.synonym_text("zzz", [], []) is None


def test_more_tools_formatters():
    ics = "BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:20261225\r\nSUMMARY:Christmas\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nDTSTART:20261231T100000Z\r\nSUMMARY:Timed\r\nEND:VEVENT\r\n"
    assert F.ics_holidays(ics) == [{"date": "2026-12-25", "name": "Christmas", "localName": ""}]
    u = F.urban_text({"list": [{"word": "rizz", "definition": "[charisma] and style", "example": "He has [rizz]", "thumbs_up": 5, "thumbs_down": 1}]}, "rizz")
    assert "charisma and style" in u and "[" not in u and "👍 5" in u and F.urban_text({"list": []}, "x") is None
    cap, prev = F.song_text({"results": [{"trackName": "Kesariya", "artistName": "Arijit", "collectionName": "Brahmastra", "primaryGenreName": "Bollywood", "releaseDate": "2022-07-17T07:00:00Z",
                                         "trackTimeMillis": 268000, "previewUrl": "https://a.m4a", "trackViewUrl": "https://music.apple.com/x"}]})
    assert "Kesariya" in cap and "4:28" in cap and prev == "https://a.m4a" and F.song_text({"results": []}) is None
    assert "⭐ 1,000" in F.github_text({"full_name": "a/b", "html_url": "https://github.com/a/b", "description": "d", "stargazers_count": 1000, "forks_count": 1, "open_issues_count": 2, "language": "C", "license": {"spdx_id": "MIT"}, "pushed_at": "2026-01-01T00:00:00Z"}, True)
    assert "Linus" in F.github_text({"login": "torvalds", "name": "Linus", "html_url": "https://github.com/torvalds", "public_repos": 5, "followers": 10, "following": 0, "created_at": "2011-01-01"}, False)
    assert F.github_text({"message": "Not Found"}, False) is None
    nm = F.name_text("rahul", {"age": 38}, {"gender": "male", "probability": 0.99}, {"country": [{"country_id": "IN", "probability": 0.8}]})
    assert "~38" in nm and "male (99%)" in nm and "IN 80%" in nm and F.name_text("zz", {}, {}, {}) is None
    assert F.yt_id("https://youtu.be/dQw4w9WgXcQ?t=5") == "dQw4w9WgXcQ" and F.yt_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&x=1") == "dQw4w9WgXcQ"
    assert F.yt_id("https://youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ" and F.yt_id("https://example.com") is None
