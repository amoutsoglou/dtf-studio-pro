# Colour Profiles (ICC)

The `ISOcoated_v2_eci.icc` file is **NOT included** in the repo: the ECI licence does not permit
free redistribution.

Download it for free from the ECI (https://www.eci.org → Downloads → "ECI Offset 2009")
and place the file `ISOcoated_v2_eci.icc` in this folder.

Without the profile the app works normally: the colour goes into the PDF as DeviceCMYK
(simple conversion) and Flexi handles colour management with its own profile.