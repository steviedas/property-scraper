SELECT *
FROM properties.properties
WHERE 
    -- 1. MUST be one of these house types AND have a character feature
    (
        description ILIKE ANY (ARRAY['%detached%', '%semi-detached%', '%terraced%', '%end of terrace%'])
    )
    AND (
        description ILIKE '%high%ceiling%'
    )
    -- 2. AND MUST NOT have ANY of these "non-house" or "flat-like" terms
    AND NOT (
        description ILIKE ANY (ARRAY[
            -- Property Types (The usual suspects)
            '%flat%', '%apartment%', '%maisonette%', '%studio%', '%unit%', '%bungalow%',
            -- House-to-Flat Conversions
            '%conversion%', '%first floor%', '%second floor%', '%top floor%', '%split level%',
            -- Maritime / Mobile
            '%boat%', '%yacht%', '%barge%', '%vessel%', '%mooring%', '%marina%', '%caravan%',
            -- Legal / Red Flags
            '%leasehold%', '%service charge%', '%ground rent%', '%shared ownership%', 
            '%cash buyers only%', '%no planning%', '%auction%', '%retirement%'
        ])
    )
ORDER BY price ASC;