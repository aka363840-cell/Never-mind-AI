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
