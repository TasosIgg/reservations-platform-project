# ----- CONFIGURE YOUR EDITOR TO USE 4 SPACES PER TAB ----- #
import pymysql
# Example usage:
db_config = {
    'host': 'localhost',
    'user': 'root',  # Change to your MySQL username
    'password': 'your_password',  # Change to your MySQL password
    'database': 'Airbnb'  # This should be the name of your MySQL database (remove `.sql`)
}

""" By default, pymysql cursors return results as tuples. Each tuple represents a row from the database, 
    and you access the columns by their numerical index (e.g., row[0], row[1]).
    pymysql.cursors.DictCursor changes this behavior. Instead of tuples, it returns results as dictionaries.
"""

def checkIfPropertyExists(location_a, property_type_a):
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    query = """
        SELECT COUNT(*)
        FROM
            property p, property_has_type pt, propertytype t
        WHERE
            p.property_id = pt.property_id
            AND pt.type_id = t.type_id
            AND p.location = %s
            AND t.type_name = %s
    """

    cursor.execute(query, (location_a, property_type_a))
    count = cursor.fetchone()[0]
    connection.close()

    result = ("yes",) if count > 0 else ("no",)
    return [("Exists",), result]



def selectTopNhosts(N):
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    query = """
        SELECT
            t.type_name,
            h.host_id,
            COUNT(p.property_id) AS total_properties
        FROM
            property p, property_has_type pt, propertytype t, host h
        WHERE
            p.property_id = pt.property_id
            AND pt.type_id = t.type_id
            AND p.host_id = h.host_id
        GROUP BY
            t.type_name, h.host_id
        ORDER BY
            t.type_name, total_properties DESC
    """

    cursor.execute(query)
    rows = cursor.fetchall()
    connection.close()

    # Now we need to split by type_name and take Top N per type
    from collections import defaultdict

    result = [("Type Name", "Host ID", "Total Properties")]
    type_host_dict = defaultdict(list)

    for row in rows:
        type_host_dict[row[0]].append(row)

    for type_name, hosts in type_host_dict.items():
        top_hosts = hosts[:N]
        result.extend(top_hosts)

    return result


def findMatchingProperties(guest_id):
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    # Step 1: Collect wishlist-based amenities
    cursor.execute("""
        SELECT DISTINCT pa.amenity_id
        FROM wishlist_has_property wp, property_has_amenity pa
        WHERE wp.property_id = pa.property_id
          AND wp.wishlist_id IN (
              SELECT wishlist_id FROM wishlist WHERE guest_id = %s
          )
    """, (guest_id,))
    wishlist_amenities = [row[0] for row in cursor.fetchall()]

    # Step 2: Collect rules from past bookings
    cursor.execute("""
        SELECT DISTINCT pr.rule_id
        FROM booking b, property_has_rule pr
        WHERE b.property_id = pr.property_id
          AND b.guest_id = %s
    """, (guest_id,))
    booked_rules = [row[0] for row in cursor.fetchall()]

    # Step 3: Collect hosts guest has already booked with
    cursor.execute("""
        SELECT DISTINCT p.host_id
        FROM booking b, property p
        WHERE b.property_id = p.property_id
          AND b.guest_id = %s
    """, (guest_id,))
    previous_hosts = [row[0] for row in cursor.fetchall() if row[0] is not None]

    # Step 4: Return early if no preferences found
    if not wishlist_amenities or not booked_rules:
        connection.close()
        return [("Property ID", "Property Name", "Amenities", "House Rules")]

    # Step 5: Build improved query using EXISTS
    format_amenities = ','.join(['%s'] * len(wishlist_amenities))
    format_rules = ','.join(['%s'] * len(booked_rules))
    params = wishlist_amenities + booked_rules

    query = f"""
        SELECT DISTINCT p.property_id, p.name
        FROM property p
        WHERE 
            EXISTS (
                SELECT 1 FROM property_has_amenity pa
                WHERE pa.property_id = p.property_id
                  AND pa.amenity_id IN ({format_amenities})
            )
          AND EXISTS (
                SELECT 1 FROM property_has_rule pr
                WHERE pr.property_id = p.property_id
                  AND pr.rule_id IN ({format_rules})
            )
    """

    if previous_hosts:
        format_hosts = ','.join(['%s'] * len(previous_hosts))
        query += f" AND p.host_id NOT IN ({format_hosts})"
        params += previous_hosts

    query += " ORDER BY p.property_id ASC"
    cursor.execute(query, params)
    properties = cursor.fetchall()

    # Step 6: Gather full details (amenities and house rules)
    result = [("Property ID", "Property Name", "Amenities", "House Rules")]

    for property_id, property_name in properties:
        # Fetch amenities
        cursor.execute("""
            SELECT a.amenity_name
            FROM property_has_amenity pa, amenity a
            WHERE pa.amenity_id = a.amenity_id AND pa.property_id = %s
        """, (property_id,))
        amenities = [row[0] for row in cursor.fetchall()]

        # Fetch house rules
        cursor.execute("""
            SELECT hr.rule_name
            FROM property_has_rule pr, houserule hr
            WHERE pr.rule_id = hr.rule_id AND pr.property_id = %s
        """, (property_id,))
        rules = [row[0] for row in cursor.fetchall()]

        result.append((property_id, property_name, ', '.join(amenities), ', '.join(rules)))

    connection.close()
    return result


def countWordsForProperties(N, M):
    from collections import Counter
    import re
    import nltk

    # Download the stopwords data from NLTK
    nltk.download('stopwords')

    from nltk.corpus import stopwords

    # Access the stopwords list
    default_stop_words = set(stopwords.words('english'))
    custom_stop_words = {
    'property', 'properties', 'room', 'rooms', 'place', 'places', 'stay', 'stayed', 'host', 'hosts', 'booking',
    'location', 'apartment', 'house', 'unit', 'area', 'areas', 'city', 'neighborhood', 'neighbourhood',
    'price', 'night', 'nights', 'trip', 'visit', 'check', 'checked', 'arrival',
    'staff', 'service', 'value'
    }

    stop_words = default_stop_words.union(custom_stop_words)

    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    result = [("Property ID", "Name", "Location", "Guest Count", "Amenities", "Top Words")]

    # Find properties meeting conditions
    query_properties = """
        SELECT p.property_id, p.name, p.location, COUNT(DISTINCT b.guest_id) as guest_count
        FROM booking b, property p
        WHERE b.property_id = p.property_id
        GROUP BY p.property_id
        HAVING guest_count >= %s
    """
    cursor.execute(query_properties, (N,))
    properties = cursor.fetchall()

    total_count = 0

    for property_id, name, location, guest_count in properties:
        # Check reviews
        cursor.execute(
            "SELECT COUNT(*) FROM review WHERE property_id = %s",
            (property_id,)
        )
        review_count = cursor.fetchone()[0]
        if review_count == 0:
            continue

        # Check amenities
        cursor.execute(
            "SELECT COUNT(*) FROM property_has_amenity WHERE property_id = %s",
            (property_id,)
        )
        amenity_count = cursor.fetchone()[0]
        if amenity_count < 2:
            continue

        # Check wishlist exclusion
        cursor.execute(
            "SELECT COUNT(*) FROM wishlist_has_property WHERE property_id = %s",
            (property_id,)
        )
        wishlist_count = cursor.fetchone()[0]
        if wishlist_count > 0:
            continue

        total_count += 1

        # Get amenities
        cursor.execute(
            "SELECT a.amenity_name FROM property_has_amenity pa, amenity a WHERE pa.amenity_id = a.amenity_id AND pa.property_id = %s",
            (property_id,)
        )
        amenities = [row[0] for row in cursor.fetchall()]

        # Get review comments
        cursor.execute(
            "SELECT comment FROM review WHERE property_id = %s",
            (property_id,)
        )
        comments = [row[0] for row in cursor.fetchall()]

        words = []
        for comment in comments:
            words += re.findall(r'\w+', comment.lower())
        words = [w for w in words if w not in stop_words]

        common_words = Counter(words).most_common(M)
        top_words = ', '.join(word for word, _ in common_words)

        result.append((property_id, name, location, guest_count, ', '.join(amenities), top_words))

    result.append(("Total Matching Properties", total_count))
    connection.close()
    return result


def findCommonPropertiesAndGuests(a, b):
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    query = """
        SELECT DISTINCT
            p.name AS property_name,
            b1.guest_id AS guest_c,
            b2.guest_id AS guest_d,
            %s AS guest_a,
            %s AS guest_b
        FROM
            booking b1,
            booking b2,
            property p
        WHERE
            b1.property_id = p.property_id
            AND b2.property_id = p.property_id
            AND b1.guest_id < b2.guest_id
            AND b1.guest_id NOT IN (%s, %s)
            AND b2.guest_id NOT IN (%s, %s)
            AND EXISTS (
                SELECT 1
                FROM booking ba
                WHERE ba.guest_id = %s
                AND ba.property_id = b1.property_id
            )
            AND EXISTS (
                SELECT 1
                FROM booking bb
                WHERE bb.guest_id = %s
                AND bb.property_id = b2.property_id
            )
    """

    cursor.execute(query, (a, b, a, b, a, b, a, b))
    result = cursor.fetchall()
    connection.close()

    final_result = [("Property Name", "Guest C", "Guest D", "Guest A", "Guest B")]
    final_result.extend(result)

    return final_result



def highValueHost(min_price_booking, min_rating_review, min_avg_price_host, min_avg_rating_host):
    from collections import Counter

    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    try:
        # Step 1: Find high value hosts
        cursor.execute("""
            SELECT host_id
            FROM property
            GROUP BY host_id
            HAVING AVG(price) >= %s AND AVG(rating) >= %s
        """, (min_avg_price_host, min_avg_rating_host))
        high_value_hosts = [row[0] for row in cursor.fetchall()]
        if not high_value_hosts:
            return [("Amenity Name", "Frequency")]

        # Step 2: Find properties of high value hosts
        format_hosts = ','.join(['%s'] * len(high_value_hosts))
        cursor.execute(f"""
            SELECT property_id
            FROM property
            WHERE host_id IN ({format_hosts})
        """, high_value_hosts)
        host_property_ids = [row[0] for row in cursor.fetchall()]
        if not host_property_ids:
            return [("Amenity Name", "Frequency")]

        # Step 3: Find high value guests
        cursor.execute("""
            SELECT DISTINCT b.guest_id
            FROM booking b, property p
            WHERE b.property_id = p.property_id AND p.price >= %s
        """, (min_price_booking,))
        guests_by_price = {row[0] for row in cursor.fetchall()}

        cursor.execute("""
            SELECT DISTINCT guest_id
            FROM review
            WHERE rating >= %s
        """, (min_rating_review,))
        guests_by_rating = {row[0] for row in cursor.fetchall()}

        high_value_guests = list(guests_by_price & guests_by_rating)
        if not high_value_guests:
            return [("Amenity Name", "Frequency")]

        # Step 4: Find properties booked by high-value guests and hosted by high-value hosts
        format_props = ','.join(['%s'] * len(host_property_ids))
        format_guests = ','.join(['%s'] * len(high_value_guests))
        cursor.execute(f"""
            SELECT DISTINCT b.property_id
            FROM booking b
            WHERE b.property_id IN ({format_props})
              AND b.guest_id IN ({format_guests})
        """, host_property_ids + high_value_guests)
        filtered_property_ids = [row[0] for row in cursor.fetchall()]
        if not filtered_property_ids:
            return [("Amenity Name", "Frequency")]

        # Step 5: Find the amenities of these properties and count their frequencies
        format_filtered_props = ','.join(['%s'] * len(filtered_property_ids))
        cursor.execute(f"""
            SELECT a.amenity_name
            FROM property_has_amenity pa, amenity a
            WHERE pa.amenity_id = a.amenity_id
              AND pa.property_id IN ({format_filtered_props})
        """, filtered_property_ids)
        amenities = [row[0] for row in cursor.fetchall()]

        counter = Counter(amenities)
        result = [("Amenity Name", "Frequency")]
        result.extend(counter.most_common())

        return result

    finally:
        connection.close()



def recommendProperty(guest_id, desired_location, desired_amenities, max_price, min_rating):
    connection = pymysql.connect(**db_config)
    cursor = connection.cursor()

    # Factors for each amenity (fᵢ)
    weights_dict = {
        "Wi-Fi": 0.5, "Air Conditioning": 0.4, "Balcony": 0.3, "Pool": 0.5, "Gym": 0.3,
        "Parking": 0.4, "Elevator": 0.2, "Pet Friendly": 0.2, "Beach Access": 0.5,
        "Fireplace": 0.2, "BBQ Grill": 0.2, "Coffee Maker": 0.1, "Dishwasher": 0.1,
        "Microwave": 0.1, "Refrigerator": 0.1, "Washer & Dryer": 0.3, "Laptop Workspace": 0.3,
        "Streaming Services": 0.2, "Smart TV": 0.2, "Soundproof Rooms": 0.2, "Sauna": 0.1,
        "Hot Tub": 0.3, "Tennis Court": 0.1, "Free Breakfast": 0.1, "Child-Friendly": 0.2,
        "Garden": 0.2, "Bicycle Rental": 0.1, "Housekeeping": 0.1, "Room Service": 0.1,
        "Security System": 0.1
    }

    try:
        # Step 1: Find candidate properties
        cursor.execute("""
            SELECT property_id, name, rating, price
            FROM property
            WHERE location = %s AND price <= %s AND rating >= %s
        """, (desired_location, max_price, min_rating))
        properties = cursor.fetchall()

        if not properties:
            connection.close()
            return [("Error", "No suitable properties found")]

        best_score = -1
        best_properties = []

        for prop_id, name, rating, price in properties:
            # Fetch amenities for the property
            cursor.execute("""
                SELECT a.amenity_name
                FROM property_has_amenity pa, amenity a
                WHERE pa.amenity_id = a.amenity_id AND pa.property_id = %s
            """, (prop_id,))
            prop_amenities = [row[0] for row in cursor.fetchall()]

            # Step 2: Weighted amenity score = Σ (wᵢ × factorᵢ)
            amenity_score = sum(
                weights_dict.get(amenity, 0) * factor
                for amenity, factor in desired_amenities.items() 
                if amenity in prop_amenities
            )

            # Step 3: Combine with rating (linear)
            combined_score = (float(rating) * 0.7) + (float(amenity_score) * 0.3)
            

            if combined_score > best_score:
                best_score = combined_score
                best_properties = [(prop_id, name)]
            elif combined_score == best_score:
                best_properties.append((prop_id, name))

        if not best_properties:
            connection.close()
            return [("Error", "No optimal property found")]

        # Step 4: Create wishlist
        cursor.execute("SELECT MAX(wishlist_id) FROM wishlist")
        max_id = cursor.fetchone()[0]
        new_wishlist_id = 1 if max_id is None else max_id + 1

        cursor.execute("""
            INSERT INTO wishlist (wishlist_id, guest_id, name, privacy)
            VALUES (%s, %s, %s, 'Private')
        """, (new_wishlist_id, guest_id, "Recommended Properties"))

        for prop_id, _ in best_properties:
            cursor.execute("""
                INSERT INTO wishlist_has_property (wishlist_id, property_id)
                VALUES (%s, %s)
            """, (new_wishlist_id, prop_id))

        connection.commit()
        connection.close()

        result = [("Status", "Property ID", "Property Name")]
        for prop_id, name in best_properties:
            result.append(("ok", prop_id, name))

        return result

    except Exception as e:
        connection.rollback()
        connection.close()
        return [("Error", str(e))]



