import LocalAnimations
import XCTest

final class FolderEmoticonTests: XCTestCase {
    func testStaticAndAnimatedFolderAssets() {
        let cases: [(FolderEmoticon, String, String)] = [
            (.channels, "Icon_Sidebar_Channel", "menu_channel"),
            (.emoji("📢"), "Icon_Sidebar_Channel", "menu_channel"),
            (.unmuted, "Icon_Sidebar_Unmuted", "menu_unmuted"),
            (.emoji("🔔"), "Icon_Sidebar_Unmuted", "menu_unmuted"),
            (.emoji("🐶"), "Icon_Sidebar_Animal", "menu_folder_animal"),
            (.emoji("🐱"), "Icon_Sidebar_Animal", "menu_folder_animal"),
            (.emoji("🍷"), "Icon_Sidebar_Wine", "menu_folder_folder"),
            (.emoji("🎭"), "Icon_Sidebar_Mask", "menu_folder_folder"),
            (.folder, "Icon_Sidebar_Folder", "menu_folder_folder"),
            (.emoji("🗂"), "Icon_Sidebar_Folder", "menu_folder_folder"),
            (.emoji("🦦"), "Icon_Sidebar_Folder", "menu_folder_folder"),
        ]
        for (emoticon, icon, animation) in cases {
            XCTAssertEqual(emoticon.iconName, icon)
            XCTAssertEqual(emoticon.drawable.rawValue, animation, icon)
        }
    }
}
