"""Writes ios/Nasby.xcodeproj/project.pbxproj and its shared scheme.

    python3 ios/dev/make_project.py

Files join their target by themselves (folder-synchronized groups), so this is only run when a
target or a build setting changes. Change it here rather than in Xcode, or the next run undoes it.
The ids are fixed, so a run that changes nothing leaves the file as it was.
"""
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = "0A0000000000000000000"


def i(n):
    return f"{P}{n:03X}"


PROJ, MAIN, PRODS, XC = i(1), i(2), i(3), i(0x15)

# name, folder ids, product, product type, what it builds from, base for its other ids
TARGETS = [
    dict(name="Nasby", id=i(0x20), product=i(0x30), file="Nasby.app", kind="application", ptype="wrapper.application",
         groups=["Nasby", "Shared"], base=0x40, lists=0x73),
    dict(name="NasbyTests", id=i(0x21), product=i(0x31), file="NasbyTests.xctest", kind="bundle.unit-test", ptype="wrapper.cfbundle",
         groups=["NasbyTests"], base=0x50, lists=0x76, dep=(i(0x80), i(0x81))),
    dict(name="NasbyUITests", id=i(0x22), product=i(0x32), file="NasbyUITests.xctest", kind="bundle.ui-testing", ptype="wrapper.cfbundle",
         groups=["NasbyUITests"], base=0x60, lists=0x79, dep=(i(0x82), i(0x83))),
    dict(name="ShareExtension", id=i(0x23), product=i(0x33), file="ShareExtension.appex", kind="app-extension", ptype="wrapper.app-extension",
         groups=["ShareExtension", "Shared"], base=0xA0, lists=0xA8, embed=(i(0xB0), i(0xB1), i(0xB2))),
    dict(name="NotifyExtension", id=i(0x27), product=i(0x37), file="NotifyExtension.appex", kind="app-extension", ptype="wrapper.app-extension",
         groups=["NotifyExtension", "Shared"], base=0x1C0, lists=0x1C8, embed=(i(0x1D0), i(0x1D1), i(0x1D2))),
]
if os.path.isdir(os.path.join(HERE, "FilesExtension")):
    TARGETS.append(dict(name="FilesExtension", id=i(0x24), product=i(0x34), file="FilesExtension.appex", kind="app-extension", ptype="wrapper.app-extension",
                        groups=["FilesExtension", "Shared"], base=0xC0, lists=0xC8, embed=(i(0xD0), i(0xD1), i(0xD2))))
APP = TARGETS[0]
# The Mac app: the same code for another platform, in a target of its own, so that nothing of the iPhone's changes.
MAC = dict(name="NasbyMac", id=i(0x25), product=i(0x35), file="Nasby.app", kind="application", ptype="wrapper.application",
           groups=["NasbyMac", "Nasby", "Shared"], base=0xE0, lists=0xE8)
TARGETS += [MAC, dict(name="NasbyMacTests", id=i(0x26), product=i(0x36), file="NasbyMacTests.xctest", kind="bundle.unit-test", ptype="wrapper.cfbundle",
                      groups=["NasbyTests", "NasbyMacTests"], base=0xF0, lists=0xF8, dep=(i(0x84), i(0x85)), host=MAC)]
# Files of a shared folder that a target leaves out, by folder and then by target
LEFT_OUT = {"NasbyTests": {"NasbyMacTests": ["AccountsTests.swift","BackTests.swift","BackupTests.swift","BackupWholeTests.swift","ButtonShapesTests.swift","FilesMoreTests.swift","HomeHeadingTests.swift","IPadTests.swift","KeyboardTests.swift","ListRowsTests.swift","PageBarTests.swift","PeopleAccountsTests.swift","PlaceTests.swift","ReviewHeadTests.swift","RulesFixTests.swift","ScrollBarTests.swift","SentOnTests.swift","SpaceTests.swift","TuneT6Tests.swift","PhotosFixTests.swift","ReaderTests.swift","SigningOutTests.swift","SquidTests.swift","UpdatesTests.swift","UpkeepFixTests.swift","PhotosMoreTests.swift","RowsTests.swift","TabRowTests.swift","FilesFixTests.swift","TuneT9Tests.swift"]}}
EXTENSIONS = [t for t in TARGETS if t["kind"] == "app-extension"]
GROUPS = {"Nasby": i(0x10), "Shared": i(0x11), "NasbyTests": i(0x12), "NasbyUITests": i(0x13), "Config": i(0x14),
          "ShareExtension": i(0x16), "FilesExtension": i(0x17), "NasbyMac": i(0x18), "NasbyMacTests": i(0x19),
          "NotifyExtension": i(0x1A)}
EMBED = i(0x90)


def settings(d):
    return "".join(f"\t\t\t\t{k} = {v};\n" for k, v in d.items())


def config(id_, name, d, base=None):
    b = f"\t\t\tbaseConfigurationReference = {base};\n" if base else ""
    return f"\t\t{id_} /* {name} */ = {{\n\t\t\tisa = XCBuildConfiguration;\n{b}\t\t\tbuildSettings = {{\n{settings(d)}\t\t\t}};\n\t\t\tname = {name};\n\t\t}};\n"


common = {
    "ALWAYS_SEARCH_USER_PATHS": "NO", "CLANG_ENABLE_MODULES": "YES", "CLANG_ENABLE_OBJC_ARC": "YES",
    "ENABLE_USER_SCRIPT_SANDBOXING": "YES", "GCC_C_LANGUAGE_STANDARD": "gnu17", "SDKROOT": "iphoneos",
    "LOCALIZATION_PREFERS_STRING_CATALOGS": "YES", "ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS": "YES",
    "SWIFT_STRICT_CONCURRENCY": "complete",
}
debug = dict(common, DEBUG_INFORMATION_FORMAT="dwarf", ENABLE_TESTABILITY="YES", GCC_OPTIMIZATION_LEVEL="0", ONLY_ACTIVE_ARCH="YES",
             SWIFT_ACTIVE_COMPILATION_CONDITIONS='"DEBUG $(inherited)"', SWIFT_OPTIMIZATION_LEVEL='"-Onone"', GCC_PREPROCESSOR_DEFINITIONS='("DEBUG=1", "$(inherited)")')
release = dict(common, DEBUG_INFORMATION_FORMAT='"dwarf-with-dsym"', ENABLE_NS_ASSERTIONS="NO", SWIFT_COMPILATION_MODE="wholemodule", VALIDATE_PRODUCT="YES")


def extension(name, suffix):
    return {
        "GENERATE_INFOPLIST_FILE": "YES", "INFOPLIST_FILE": f'"Config/{name}-Info.plist"',
        "INFOPLIST_KEY_CFBundleDisplayName": "Nasby", "CODE_SIGN_ENTITLEMENTS": f'"Config/{name}.entitlements"',
        "LD_RUNPATH_SEARCH_PATHS": '("$(inherited)", "@executable_path/Frameworks", "@executable_path/../../Frameworks")',
        "PRODUCT_BUNDLE_IDENTIFIER": f'"$(NASBY_BUNDLE_ID).{suffix}"', "PRODUCT_NAME": '"$(TARGET_NAME)"',
        "SKIP_INSTALL": "YES", "APPLICATION_EXTENSION_API_ONLY": "YES", "SWIFT_EMIT_LOC_STRINGS": "YES",
    }


ON_A_MAC = {"SDKROOT": "macosx", "SUPPORTED_PLATFORMS": "macosx", "MACOSX_DEPLOYMENT_TARGET": "15.0", "COMBINE_HIDPI_IMAGES": "YES"}

BUILD = {
    "Nasby": {
        "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
        "GENERATE_INFOPLIST_FILE": "YES", "INFOPLIST_FILE": '"Config/Nasby-Info.plist"', "CODE_SIGN_ENTITLEMENTS": '"Config/Nasby.entitlements"',
        "INFOPLIST_KEY_CFBundleDisplayName": "Nasby",       # the launch screen is in the Info.plist: it has a color
        "INFOPLIST_KEY_UISupportedInterfaceOrientations": '"UIInterfaceOrientationPortrait UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight"',
        "INFOPLIST_KEY_UISupportedInterfaceOrientations_iPad": '"UIInterfaceOrientationPortrait UIInterfaceOrientationPortraitUpsideDown UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight"',
        "INFOPLIST_KEY_LSApplicationCategoryType": '"public.app-category.productivity"',
        "LD_RUNPATH_SEARCH_PATHS": '("$(inherited)", "@executable_path/Frameworks")',
        "PRODUCT_BUNDLE_IDENTIFIER": '"$(NASBY_BUNDLE_ID)"', "PRODUCT_NAME": '"$(TARGET_NAME)"', "SWIFT_EMIT_LOC_STRINGS": "YES",
    },
    "NasbyTests": {"GENERATE_INFOPLIST_FILE": "YES", "PRODUCT_BUNDLE_IDENTIFIER": '"$(NASBY_BUNDLE_ID).tests"', "PRODUCT_NAME": '"$(TARGET_NAME)"',
                    "BUNDLE_LOADER": '"$(TEST_HOST)"', "TEST_HOST": '"$(BUILT_PRODUCTS_DIR)/Nasby.app/$(BUNDLE_EXECUTABLE_FOLDER_PATH)/Nasby"'},
    "NasbyUITests": {"GENERATE_INFOPLIST_FILE": "YES", "PRODUCT_BUNDLE_IDENTIFIER": '"$(NASBY_BUNDLE_ID).uitests"', "PRODUCT_NAME": '"$(TARGET_NAME)"', "TEST_TARGET_NAME": "Nasby"},
    "NasbyMac": {
        **ON_A_MAC, "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
        "GENERATE_INFOPLIST_FILE": "YES", "INFOPLIST_FILE": '"Config/NasbyMac-Info.plist"', "CODE_SIGN_ENTITLEMENTS": '"Config/NasbyMac.entitlements"',
        "INFOPLIST_KEY_CFBundleDisplayName": "Nasby", "INFOPLIST_KEY_LSApplicationCategoryType": '"public.app-category.productivity"',
        "ENABLE_HARDENED_RUNTIME": "YES", "LD_RUNPATH_SEARCH_PATHS": '("$(inherited)", "@executable_path/../Frameworks")',
        "PRODUCT_BUNDLE_IDENTIFIER": '"$(NASBY_BUNDLE_ID)"', "PRODUCT_NAME": "Nasby", "PRODUCT_MODULE_NAME": "Nasby", "SWIFT_EMIT_LOC_STRINGS": "YES",
    },
    "NasbyMacTests": {**ON_A_MAC, "GENERATE_INFOPLIST_FILE": "YES", "PRODUCT_BUNDLE_IDENTIFIER": '"$(NASBY_BUNDLE_ID).mactests"',
                      "PRODUCT_NAME": '"$(TARGET_NAME)"', "BUNDLE_LOADER": '"$(TEST_HOST)"',
                      "TEST_HOST": '"$(BUILT_PRODUCTS_DIR)/Nasby.app/Contents/MacOS/Nasby"'},
    "ShareExtension": extension("ShareExtension", "share"),
    "FilesExtension": extension("FilesExtension", "files"),
    "NotifyExtension": extension("NotifyExtension", "notify"),
}


def phases(t):
    return i(t["base"]), i(t["base"] + 1), i(t["base"] + 2)


def lists(t):
    return i(t["lists"]), i(t["lists"] + 1), i(t["lists"] + 2)


def target(t):
    s, f, r = phases(t)
    extra = f"\t\t\t\t{EMBED},\n" if t is APP and EXTENSIONS else ""
    deps = [t["dep"][0]] if "dep" in t else [e["embed"][0] for e in EXTENSIONS] if t is APP else []
    g = "".join(f"\t\t\t\t{GROUPS[x]},\n" for x in t["groups"])
    d = "".join(f"\t\t\t\t{x},\n" for x in deps)
    return f"""\t\t{t["id"]} /* {t["name"]} */ = {{
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = {lists(t)[0]};
\t\t\tbuildPhases = (
\t\t\t\t{s},
\t\t\t\t{f},
\t\t\t\t{r},
{extra}\t\t\t);
\t\t\tbuildRules = (
\t\t\t);
\t\t\tdependencies = (
{d}\t\t\t);
\t\t\tfileSystemSynchronizedGroups = (
{g}\t\t\t);
\t\t\tname = {t["name"]};
\t\t\tproductName = {t["name"]};
\t\t\tproductReference = {t["product"]};
\t\t\tproductType = "com.apple.product-type.{t["kind"]}";
\t\t}};
"""


def clist(ids):
    l, d, r = ids
    return f"""\t\t{l} = {{
\t\t\tisa = XCConfigurationList;
\t\t\tbuildConfigurations = (
\t\t\t\t{d},
\t\t\t\t{r},
\t\t\t);
\t\t\tdefaultConfigurationIsVisible = 0;
\t\t\tdefaultConfigurationName = Release;
\t\t}};
"""


def phase(id_, isa):
    return f"\t\t{id_} = {{isa = {isa}; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0; }};\n"


PROJECT_LISTS = (i(0x70), i(0x71), i(0x72))
proxies, deps, build_files = "", "", ""
for t in TARGETS:
    if "dep" in t:
        (dep, proxy), host = t["dep"], t.get("host", APP)
        proxies += f"\t\t{proxy} = {{isa = PBXContainerItemProxy; containerPortal = {PROJ}; proxyType = 1; remoteGlobalIDString = {host['id']}; remoteInfo = {host['name']}; }};\n"
        deps += f"\t\t{dep} = {{isa = PBXTargetDependency; target = {host['id']}; targetProxy = {proxy}; }};\n"
for e in EXTENSIONS:
    dep, proxy, bf = e["embed"]
    proxies += f"\t\t{proxy} = {{isa = PBXContainerItemProxy; containerPortal = {PROJ}; proxyType = 1; remoteGlobalIDString = {e['id']}; remoteInfo = {e['name']}; }};\n"
    deps += f"\t\t{dep} = {{isa = PBXTargetDependency; target = {e['id']}; targetProxy = {proxy}; }};\n"
    build_files += f"\t\t{bf} /* {e['file']} in Embed Foundation Extensions */ = {{isa = PBXBuildFile; fileRef = {e['product']}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, ); }}; }};\n"

embed_files = "".join(f"\t\t\t\t{e['embed'][2]},\n" for e in EXTENSIONS)
embed = f"""\t\t{EMBED} /* Embed Foundation Extensions */ = {{
\t\t\tisa = PBXCopyFilesBuildPhase;
\t\t\tbuildActionMask = 2147483647;
\t\t\tdstPath = "";
\t\t\tdstSubfolderSpec = 13;
\t\t\tfiles = (
{embed_files}\t\t\t);
\t\t\tname = "Embed Foundation Extensions";
\t\t\trunOnlyForDeploymentPostprocessing = 0;
\t\t}};
""" if EXTENSIONS else ""

used = ["Nasby", "Shared"] + [e["name"] for e in EXTENSIONS] + ["NasbyTests", "NasbyUITests", "NasbyMac", "NasbyMacTests", "Config"]
ids = {t["name"]: t["id"] for t in TARGETS}
left_out = [(g, name, files, i(0x100 + n)) for n, (g, name, files) in enumerate((g, name, files) for g, by in LEFT_OUT.items() for name, files in by.items()) if files]
exceptions = "".join(f"\t\t{id_} = {{isa = PBXFileSystemSynchronizedBuildFileExceptionSet; membershipExceptions = ({''.join(f'{chr(34)}{f}{chr(34)}, ' for f in files)}); target = {ids[name]}; }};\n"
                     for g, name, files, id_ in left_out)
def excepting(g):
    own = "".join(f"{id_}, " for at, _, _, id_ in left_out if at == g)
    return f"exceptions = ({own}); " if own else ""
group_refs = "".join(f"\t\t{GROUPS[g]} /* {g} */ = {{isa = PBXFileSystemSynchronizedRootGroup; {excepting(g)}path = {g}; sourceTree = \"<group>\"; }};\n" for g in used)
products = "".join(f"\t\t{t['product']} /* {t['file']} */ = {{isa = PBXFileReference; explicitFileType = {t['ptype']}; includeInIndex = 0; path = {t['file']}; sourceTree = BUILT_PRODUCTS_DIR; }};\n" for t in TARGETS)
configs = config(PROJECT_LISTS[1], "Debug", debug, XC) + config(PROJECT_LISTS[2], "Release", release, XC)
for t in TARGETS:
    configs += config(lists(t)[1], "Debug", BUILD[t["name"]]) + config(lists(t)[2], "Release", BUILD[t["name"]])
attrs = "".join(f"\t\t\t\t\t{t['id']} = {{CreatedOnToolsVersion = 16.0; {'TestTargetID = ' + t.get('host', APP)['id'] + '; ' if 'dep' in t else ''}}};\n" for t in TARGETS)
nl = "\n"

out = f"""// !$*UTF8*$!
{{
\tarchiveVersion = 1;
\tclasses = {{
\t}};
\tobjectVersion = 77;
\tobjects = {{

/* Begin PBXBuildFile section */
{build_files}/* End PBXBuildFile section */

/* Begin PBXContainerItemProxy section */
{proxies}/* End PBXContainerItemProxy section */

/* Begin PBXCopyFilesBuildPhase section */
{embed}/* End PBXCopyFilesBuildPhase section */

/* Begin PBXFileReference section */
{products}\t\t{XC} /* Base.xcconfig */ = {{isa = PBXFileReference; lastKnownFileType = text.xcconfig; name = Base.xcconfig; path = Config/Base.xcconfig; sourceTree = "<group>"; }};
/* End PBXFileReference section */

/* Begin PBXFileSystemSynchronizedBuildFileExceptionSet section */
{exceptions}/* End PBXFileSystemSynchronizedBuildFileExceptionSet section */

/* Begin PBXFileSystemSynchronizedRootGroup section */
{group_refs}/* End PBXFileSystemSynchronizedRootGroup section */

/* Begin PBXFrameworksBuildPhase section */
{"".join(phase(phases(t)[1], "PBXFrameworksBuildPhase") for t in TARGETS)}/* End PBXFrameworksBuildPhase section */

/* Begin PBXGroup section */
\t\t{MAIN} = {{
\t\t\tisa = PBXGroup;
\t\t\tchildren = (
{"".join(f"{chr(9) * 4}{GROUPS[g]},{nl}" for g in used)}\t\t\t\t{PRODS},
\t\t\t);
\t\t\tsourceTree = "<group>";
\t\t}};
\t\t{PRODS} /* Products */ = {{
\t\t\tisa = PBXGroup;
\t\t\tchildren = (
{"".join(f"{chr(9) * 4}{t['product']},{nl}" for t in TARGETS)}\t\t\t);
\t\t\tname = Products;
\t\t\tsourceTree = "<group>";
\t\t}};
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
{"".join(target(t) for t in TARGETS)}/* End PBXNativeTarget section */

/* Begin PBXProject section */
\t\t{PROJ} /* Project object */ = {{
\t\t\tisa = PBXProject;
\t\t\tattributes = {{
\t\t\t\tBuildIndependentTargetsInParallel = 1;
\t\t\t\tLastSwiftUpdateCheck = 1600;
\t\t\t\tLastUpgradeCheck = 1600;
\t\t\t\tTargetAttributes = {{
{attrs}\t\t\t\t}};
\t\t\t}};
\t\t\tbuildConfigurationList = {PROJECT_LISTS[0]};
\t\t\tdevelopmentRegion = en;
\t\t\thasScannedForEncodings = 0;
\t\t\tknownRegions = (
\t\t\t\ten,
\t\t\t\tBase,
\t\t\t);
\t\t\tmainGroup = {MAIN};
\t\t\tminimizedProjectReferenceProxies = 1;
\t\t\tpreferredProjectObjectVersion = 77;
\t\t\tproductRefGroup = {PRODS};
\t\t\tprojectDirPath = "";
\t\t\tprojectRoot = "";
\t\t\ttargets = (
{"".join(f"{chr(9) * 4}{t['id']},{nl}" for t in TARGETS)}\t\t\t);
\t\t}};
/* End PBXProject section */

/* Begin PBXResourcesBuildPhase section */
{"".join(phase(phases(t)[2], "PBXResourcesBuildPhase") for t in TARGETS)}/* End PBXResourcesBuildPhase section */

/* Begin PBXSourcesBuildPhase section */
{"".join(phase(phases(t)[0], "PBXSourcesBuildPhase") for t in TARGETS)}/* End PBXSourcesBuildPhase section */

/* Begin PBXTargetDependency section */
{deps}/* End PBXTargetDependency section */

/* Begin XCBuildConfiguration section */
{configs}/* End XCBuildConfiguration section */

/* Begin XCConfigurationList section */
{clist(PROJECT_LISTS)}{"".join(clist(lists(t)) for t in TARGETS)}/* End XCConfigurationList section */
\t}};
\trootObject = {PROJ} /* Project object */;
}}
"""
with open(os.path.join(HERE, "Nasby.xcodeproj", "project.pbxproj"), "w") as f:
    f.write(out)
print("wrote project.pbxproj with", ", ".join(t["name"] for t in TARGETS))
