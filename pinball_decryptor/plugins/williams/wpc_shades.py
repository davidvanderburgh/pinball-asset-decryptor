"""The pictures of WPC games whose two halves are the other way round (PAD-2782).

A picture in four shades is two planes, and nothing in the ROM says which one the game shows twice as long, the bright
half: it is up to the routine that draws it.  Watching the games run in PinMAME, it is the first plane for about 8
animations in 10, so that is what :mod:`.wpc_art` takes, and these are the ones seen to be the other way round.  A
picture is named by the checksum of its two planes, so a game's other versions and Chicago Gaming's remakes find it too.
"""

#: ``zlib.crc32`` of the two planes as they are shown, first plane first
DARK_FIRST = frozenset((
    # bram_stokers_dracula
    0x09FE328F, 0x0DB78D76, 0x0F865C4E, 0x169C3C66, 0x1D9B7C0B, 0x2FFC8326, 0x3633D1CF, 0x3732411B,
    0x4816BD90, 0x4AB7C464, 0x4C25BA97, 0x7AD7F481, 0x7BD2E11B, 0x892EDEEB, 0x93D91997, 0x9F69213E,
    0xA13D7ABF, 0xA381CFFD, 0xA8ECC69C, 0xAB3A082F, 0xADC1EAF9, 0xB5956D50, 0xB78E9B7E, 0xBECAFE4F,
    0xC73536DD, 0xD1B33EF5, 0xD5298B2F, 0xD8C38361, 0xFEA581E9,
    # champion_pub
    0x6DA7CC99, 0xDC4FB8C2,
    # fish_tales
    0x0FDD87A3, 0x1DAE2233, 0x4AC0C9B7, 0x4CF7617C, 0x5A05B25D, 0xA63EEE3B, 0xD614CF6A, 0xEFF46AF1,
    # flintstones
    0x2891AF1D, 0x69FFBAB3,
    # judge_dredd
    0x2AAB6575, 0x32C166B0, 0x342F580D, 0x48A10ECA, 0x4B420A74, 0x70AABB69, 0xB14E00B8, 0xCF62C23E,
    0xDA66A738, 0xDD09A5CD, 0xF19E062D, 0xF49CCEB8, 0xFFA97F33,
    # medieval_madness
    0x04A55C87, 0x11F07DFC, 0x13A957CA, 0x204A5AE5, 0x28BA5423, 0x29CA1839, 0x2D1DDB13, 0x3179C917,
    0x3A9A7373, 0x3D146309, 0x3E709AA6, 0x40D6B6A0, 0x45E0108A, 0x4F113A12, 0x562F1F8B, 0x60238346,
    0x60C833B3, 0x68418118, 0x7FE461CC, 0x880273E5, 0x94C5AC44, 0x9B46E97E, 0xA7A87880, 0xABA33BB3,
    0xAE593347, 0xC1BD942B, 0xC3604C74, 0xCD07B8B5, 0xD09949B5, 0xDDFE0656, 0xE6D530E2, 0xED3E49C3,
    0xF124A701,
    # monster_bash
    0x54D2BE6D,
    # shadow
    0x0A86E48D, 0x28D58794, 0x988FC570,
))
