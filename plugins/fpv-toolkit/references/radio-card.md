# The SD card of an EdgeTX radio: rescue and replace

Belongs to the skill backup-radio. The commands of `radio.py` are explained there. Commands here are for macOS. The new-card steps were done once, with a colour radio; Linux and Windows are not tested.

## A card that cannot be read completely

`take` stops with BACKUP FAILED, on purpose. It may leave a folder `.partial-...`, which does not count as a backup.

1. Write nothing to that card and do not repair or format it.
2. Copy file by file (`cp -X`) to a new folder on the computer, `MODELS/` and `RADIO/` first. Note which files fail.
3. Run `radio.py models` on the `MODELS` folder of the rescued files. It compares them with the newest good backup. **The user must explain every LOOK AT THIS** before a rescued model is used.
4. Build a new card, below: the newest good backup, plus those rescued files that are newer and healthy.
5. Keep the rescued files in the fleet folder, in a folder whose name does **not** end in `-storage`, or they would count as a backup.

A radio without an SD card keeps this storage in its internal memory. The rescue is the same, but the memory cannot be replaced by the steps below: ask the maker or the EdgeTX community before you format it.

## A new card

Use a card reader, not the USB cable of the radio: it is much faster.

1. **Find the right disk by its size and device name, never by its volume name**: an old card may have the same name. Show the user `diskutil list` and get an explicit OK to erase that one disk. The wrong number erases another disk.
   FAT32: `diskutil eraseDisk FAT32 <NAME> MBRFormat /dev/<disk>`. Standard EdgeTX builds do not read exFAT (it is off by default in the source of 2.12.6).
2. Test the card: fill it with test data, unmount and mount it, read it back and compare, delete the data.
3. Build the whole content in a folder on the computer first. Later ones replace earlier ones:
   1. the EdgeTX SD card pack **for this radio's screen and for the installed EdgeTX version**, and the sound packs the user wants
   2. from the old card or a copy of it: what is in no pack, such as pictures, scripts, widgets and themes, **without replacing** files of step 1: `rsync -r --ignore-existing`. Do not bring old versions of a script back next to a new one
      (two ELRS scripts of different versions, for example). `inventory.txt` of the last backup lists every file that was on the old card
   3. the user's own files: sounds, pictures, themes
   4. `MODELS/`, `RADIO/`, `flights-history.csv` and `edgetx.sdcard.version` of the newest good backup: no open line in `models-to-confirm.txt`, `radio.py models` gives exit 0, and its README explains everything it lists
4. Copy that folder to the card with `ditto --norsrc --noextattr --noacl <folder> <card>`. In one measurement in the same reader this took 2.5 minutes, and an installer that writes file by file about 37 minutes.
5. Delete `._*` files, unmount, mount, and compare **by content**: `diff -rq <folder> <card>`. Only the folders that macOS makes itself may differ. `status` alone would miss a damaged sound or script of the right size.
6. `radio.py status`, and explain every line of the file list. Missing `.luac` files are normal, the radio makes them again. Then `take`, and eject last.
7. In the radio: the user checks that no warning appears at the start, that every model is there, and one model in the channel monitor, propellers off.

Keep the old card unchanged until the new one has been flown with.
