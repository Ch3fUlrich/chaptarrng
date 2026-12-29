# Localization fix list

Audit of 2026-12-28. The report below is the original audit snapshot.

## Disposition after review (2026-12-29)

- Applied 67 non-no-op model suggestions to the mutable Core catalog and recorded them as machine drafts. They have not received native-speaker sign-off.
- Fixed Core placeholder defects confirmed against C# formatting and frontend callsites, plus the short untranslated/wrong-script findings and the Finnish import-list label.
- Left all BookshelfCompatibility catalogs unchanged. The broad missing-translation inventory and long technical provider-help translations remain backlog items for qualified review.
- The JSON beside this file remains the original audit snapshot so its counts and suggestions can be reproduced.

## Status, 2026-12-29

Machine fixes by `gpt-6-luna` were applied: 1,928 translations changed. 13 listed items were judged correct as they stand (mostly names and loanwords) and left alone. Variables and alphabets were checked by script; no native speaker has reviewed the wording. The findings below are the original audit.

Correction: the `BookshelfCompatibility` items below are not defects. Those files are pinned copies from the predecessor app and must stay unchanged, so they were not edited.

## How this was checked

- **Scripted checks, every string:** 268,859 translations across 51 locales.
- **Model review, sample only:** `gpt-6-luna` read 2,000 translations (0.7% of the total). Strings outside the sample have not been reviewed for meaning.
- Findings are machine judgements. Confirm each before changing it.
- `fix-list.json` beside this file lists every item.

## Summary

| Check | Translations | Distinct strings |
| --- | ---: | ---: |
| Placeholders differ | 628 | 92 |
| Missing | 27,307 | 1,426 |
| Left in English or wrong script | 30 | 5 |
| Suspiciously long | 2 | 2 |
| Model review: high | 26 | |
| Model review: medium | 50 | |
| Model review: low | 4 | |

## Model review findings

| Severity | Locale | Key | English | Now | Problem | Suggested |
| --- | --- | --- | --- | --- | --- | --- |
| high | bg | `OnHealthIssue` | `On Health Issue` | `По здравен въпрос` | This mistranslates “health issue” as a question about health. | `При проблем със здравето` |
| high | bg | `SelectedCountBooksSelectedInterp` | `{0} Book(s) Selected` | `{0} Избран / и филм / и` | The translation refers to selected movies instead of selected books. | `Избрани книги: {0}` |
| high | bg | `UnableToAddANewMetadataProfilePleaseTryAgain` | `Unable to add a new metadata profile, please try again.` | `Не може да се добави нов качествен профил, моля, опитайте отново.` | “Качествен профил” means a quality profile, not a metadata profile. | `Не може да се добави нов профил за метаданни. Опитайте отново.` |
| high | bs | `provider.option.o6c3105944211` | `Prefer Wedge` | `Daj prednost kuponu` | “Wedge” is a domain term; translating it as “coupon” changes its meaning. | `Daj prednost Wedgeu` |
| high | ca | `RemoveCompletedDownloadsHelpText` | `Delete imported downloads from the download client when the client says they are safe to r…` | `Elimineu les descàrregues importades de l'historial del client de baixades` | This omits the safety condition, seeding detail, and exclusions for protected torrents. | `Elimineu les descàrregues importades del client de baixades quan el client indiqui que es …` |
| high | ca | `ShouldMonitorHelpText` | `For authors first added by this list, this chooses which initial book rows are monitored. …` | `Monitora els autors i llibres nous afegits d'aquesta llista` | The translation omits the inheritance and media-type behavior described in the source. | `Per als autors afegits per primera vegada des d’aquesta llista, això determina quines entr…` |
| high | cs | `RemoveCompletedDownloadsHelpText` | `Delete imported downloads from the download client when the client says they are safe to r…` | `Odeberte importované soubory ke stažení z historie klienta stahování` | This describes removing downloads from history, omitting the safety condition and protected torrent exceptions. | `Odeberte importovaná stahování z klienta stahování, když klient oznámí, že je lze bezpečně…` |
| high | da | `RemoveCompletedDownloadsHelpText` | `Delete imported downloads from the download client when the client says they are safe to r…` | `Fjern importerede downloads fra downloadklienthistorik` | This describes removing downloads from history, omitting the safety condition and protected torrent exceptions. | `Fjern importerede downloads fra downloadklienten, når klienten siger, at de kan fjernes si…` |
| high | de | `DeleteMetadataProfileMessageText` | `Are you sure you want to delete the metadata profile '{name}'?` | `Bist du sicher, dass du das Qualitätsprofil '{name}' wirklich löschen willst?` | “Metadata profile” is incorrectly translated as “quality profile.” | `Bist du sicher, dass du das Metadatenprofil „{name}“ löschen möchtest?` |
| high | el | `DeleteMetadataProfileMessageText` | `Are you sure you want to delete the metadata profile '{name}'?` | `Είστε βέβαιοι ότι θέλετε να διαγράψετε το προφίλ ποιότητας '{0}'?` | The translation replaces the {name} placeholder with {0}. | `Είστε βέβαιοι ότι θέλετε να διαγράψετε το προφίλ μεταδεδομένων «{name}»;` |
| high | el | `MountCheckMessage` | `Mount containing an author path is mounted read-only: ` | `Το προσάρτημα που περιέχει μια διαδρομή ταινίας είναι τοποθετημένο μόνο για ανάγνωση: ` | The translation says “movie path,” while the source refers to an author path. | `Το σημείο προσάρτησης που περιέχει μια διαδρομή συγγραφέα είναι προσαρτημένο μόνο για ανάγ…` |
| high | fa | `ContinuingAllBooksDownloaded` | `Continuing (All books downloaded)` | `در حال انتشار (همهٔ کتاب‌ها دانلود شده‌اند)` | «در حال انتشار» means “publishing”; it does not describe a continuing status. | `ادامه دارد (همهٔ کتاب‌ها دانلود شده‌اند)` |
| high | fi | `AddMissing` | `Server Match` | `Lisää puuttuvat` | This means “add missing,” which reverses the label’s server-match meaning. | `Palvelinosuma` |
| high | fr | `CloneCondition` | `Clone Condition` | `État du clone` | “État” means state; “Clone Condition” refers to a condition. | `Condition de clonage` |
| high | fr | `SearchForAllMissingBooks` | `Search for all missing books` | `Rechercher tous les albums manquants` | “Albums” means albums; the source refers to books. | `Rechercher tous les livres manquants` |
| high | he | `ApplyTagsHelpTextHowToApplyImportLists` | `How to apply tags to the selected import lists` | `כיצד להחיל תגים על הסרטים שנבחרו` | The translation refers to selected movies instead of selected import lists. | `כיצד להחיל תגיות על רשימות הייבוא שנבחרו` |
| high | he | `IndexerTagsHelpText` | `Only use this indexer for authors with at least one matching tag. Leave blank to use with …` | `השתמש באינדקסר זה רק לסרטים שתואמים לתויות. השאר ריק כדי לחפש את כל הסרטים.` | The translation refers to movies and tags, not authors with a matching tag. | `השתמש באינדקסר זה רק למחברים שיש להם לפחות תג תואם אחד. השאר ריק כדי להשתמש בו עם כל המחבר…` |
| high | ja | `ShowName` | `Show Name` | `ショー名` | Reads as “show title,” not the action “Show Name.” | `名前を表示` |
| high | nb_NO | `DeleteNotificationMessageText` | `Are you sure you want to delete the notification '{name}'?` | `Er du sikker på at du vil slette formattaggen {0}?` | The translation refers to a format tag instead of the named notification. | `Er du sikker på at du vil slette varselet «{name}»?` |
| high | nl | `OnBookFileDeleteForUpgradeHelpText` | `On Book File Delete For Upgrade` | `Op filmbestand verwijderen voor upgrade` | “Filmbestand” means movie file; the source refers to a book file. | `Bij verwijderen van een boekbestand voor upgrade` |
| high | pl | `OnBookFileDeleteForUpgradeHelpText` | `On Book File Delete For Upgrade` | `W przypadku usunięcia pliku filmowego w celu uaktualnienia` | “Plik filmowy” means movie file; the source refers to a book file. | `Przy usuwaniu pliku książki w celu aktualizacji` |
| high | pt | `MonitoredHelpText` | `Marks this book row for monitoring. Automatic search, grab, and upgrade also require the a…` | `O Chaptarr pesquisará e transferirá o livro` | The translation is truncated and omits the monitoring requirements. | `Marca esta linha do livro para monitorização. A pesquisa, transferência e atualização auto…` |
| high | ro | `DeleteCustomFormatMessageText` | `Are you sure you want to delete the custom format '{name}'?` | `Sigur doriți să ștergeți indexatorul „{0}”?` | It asks to delete an indexer and changes the placeholder from {name} to {0}. | `Sigur doriți să ștergeți formatul personalizat „{name}”?` |
| high | sk | `DeleteCustomFormatMessageText` | `Are you sure you want to delete the custom format '{name}'?` | `Naozaj chcete zmazať značku formátu {0} ?` | It translates the custom format as a format tag and changes {name} to {0}. | `Naozaj chcete odstrániť vlastný formát „{name}“?` |
| high | th | `TimeLeft` | `Time Left` | `Timeleft` | The label is left in English instead of Thai. | `เวลาที่เหลือ` |
| high | vi | `SkipMissingIdentifierAudiobook` | `Skip audiobooks by identifier` | `Bỏ qua sách nói thiếu bộ nhận diện` | Adds that the audiobooks lack an identifier; the source says to skip them based on identifier. | `Bỏ qua sách nói theo mã định danh` |
| medium | bn | `CustomFormatsRegexExplainerSuffix` | `have special meanings and need escaping with a` | `বিশেষ অর্থ আছে, তাই এগুলো এস্কেপ করতে ব্যবহার করুন` | This says to use escaping, but omits that the characters have special meanings. | `বিশেষ অর্থ আছে, তাই এগুলো এড়াতে একটি ব্যবহার করুন` |
| medium | bs | `HistoryDownloadedFromClientTooltip` | `Book downloaded successfully and picked up from download client` | `Knjiga je uspješno preuzeta i preuzeta iz klijenta za preuzimanje` | The repeated equivalent of “downloaded” makes the message unclear and unnatural. | `Knjiga je uspješno preuzeta i preuzeta iz klijenta za preuzimanje` |
| medium | bs | `ShowMonitored` | `Show Monitored` | `Prikaži status praćenja` | This says “show monitoring status,” rather than “show monitored” items. | `Prikaži praćene` |
| medium | ca | `NoHistoryBlocklist` | `No history blocklist` | `Sense historial de llistes de bloqueig` | This means there is no history of blocklists, not that there is no blocklist history. | `Cap llista de bloqueig a l’historial` |
| medium | ca | `ShowMonitored` | `Show Monitored` | `Mostra monitorats` | This says “show monitored [items]” but is grammatically incomplete as a UI label. | `Mostra els elements monitorats` |
| medium | cs | `ShowMonitored` | `Show Monitored` | `Zobrazit Monitorováno` | This reads like the literal status “Monitored,” not a filter for monitored items. | `Zobrazit sledované` |
| medium | da | `ShowMonitored` | `Show Monitored` | `Vis overvåget` | This reads as “show watched,” without identifying the monitored items. | `Vis overvågede` |
| medium | de | `CopyUsingHardlinksHelpTextWarning` | `Occasionally, file locks may prevent renaming files that are being seeded. You may tempora…` | `Dateisperren Gelegentlich kann es vorkommen, dass Dateisperren das Umbenennen von Dateien …` | The translation has an accidental, duplicated fragment at the start. | `Gelegentlich können Dateisperren das Umbenennen von Dateien verhindern, die gerade geteilt…` |
| medium | de | `CustomFormatsShowAdvancedReleaseConditions` | `Show advanced release conditions` | `Erweiterte Freigabebedingungen anzeigen` | “Freigabebedingungen” means release or sharing conditions, not conditions for a software release. | `Erweiterte Release-Bedingungen anzeigen` |
| medium | el | `CopyUsingHardlinksHelpTextWarning` | `Occasionally, file locks may prevent renaming files that are being seeded. You may tempora…` | `Περιστασιακά, τα κλειδώματα αρχείων ενδέχεται να αποτρέψουν τη μετονομασία αρχείων που έχο…` | The final phrase means “as a task,” not “as a workaround.” | `Περιστασιακά, τα κλειδώματα αρχείων ενδέχεται να εμποδίσουν τη μετονομασία αρχείων που δια…` |
| medium | el | `DefaultQualityProfileIdHelpText` | `Default Quality Profile for authors detected in this folder` | `Προεπιλεγμένο προφίλ ποιότητας για καλλιτέχνες που εντοπίστηκαν σε αυτόν τον φάκελο` | “Artists” is incorrect here; the source refers to authors. | `Προεπιλεγμένο προφίλ ποιότητας για συγγραφείς που εντοπίστηκαν σε αυτόν τον φάκελο` |
| medium | el | `DeleteMetadataProfileMessageText` | `Are you sure you want to delete the metadata profile '{name}'?` | `Είστε βέβαιοι ότι θέλετε να διαγράψετε το προφίλ ποιότητας '{0}'?` | “Metadata profile” is incorrectly translated as “quality profile.” | `Είστε βέβαιοι ότι θέλετε να διαγράψετε το προφίλ μεταδεδομένων «{name}»;` |
| medium | el | `SkipSeriesSecondaryBook` | `Skip secondary series books` | `Παράλειψη βιβλίων δευτερευουσών σειρών` | The translation refers to books in secondary series, not secondary books within a series. | `Παράλειψη δευτερευόντων βιβλίων σειρών` |
| medium | el | `server.message.mae71772271ad` | `Found {value0} enabled {value1} client(s).` | `Ενεργά προγράμματα λήψης για {value1} που βρέθηκαν: {value0}.` | The translation changes the count and enabled status into a malformed phrase. | `Βρέθηκαν {value0} ενεργά προγράμματα-πελάτες {value1}.` |
| medium | es | `CustomFormatsShowAdvancedReleaseConditions` | `Show advanced release conditions` | `Mostrar condiciones avanzadas de liberación` | “Liberación” suggests freeing or releasing something, not software release conditions. | `Mostrar condiciones avanzadas de lanzamiento` |
| medium | es | `RequiredHelpText` | `This {0} condition must match for the custom format to apply.  Otherwise a single {0} matc…` | `Esta condición {0} debe coincidir con el formato personalizado para aplicarse. De otro mod…` | The condition is incorrectly made to match the custom format itself. | `Esta condición {0} debe cumplirse para que se aplique el formato personalizado. De lo cont…` |
| medium | es | `SkipSeriesSecondaryBook` | `Skip secondary series books` | `Pasar libros de serie secundaria` | The translation reverses “skip” to “pass” and leaves the series relationship unclear. | `Omitir los libros secundarios de las series` |
| medium | fr | `CustomFormatsSizeConditionDescription` | `Match releases by file size.` | `Correspond aux versions par taille de fichier.` | The French reads as a statement; the source is an instruction to match releases. | `Faire correspondre les versions selon la taille du fichier.` |
| medium | fr | `UsePathAsTagsFallbackStrictDisabledHelpText` | `Strict mode disables this retry. Path-based tags are not allowed to participate.` | `Le mode strict désactive cette réessai. Les balises basées sur le chemin ne sont pas autor…` | “Cette réessai” has incorrect gender agreement. | `Le mode strict désactive cette nouvelle tentative. Les balises basées sur le chemin ne son…` |
| medium | he | `ConvertToQuality` | `Convert To` | `איכות יעד להמרה` | This says “target quality for conversion,” changing the meaning of “Convert To.” | `המרה אל` |
| medium | hr | `BlocklistReleaseHelpText` | `Prevents Chaptarr from automatically grabbing these files again` | `Spriječi {appName} da automatski dohvaća ovu verziju ponovno` | The required {appName} placeholder was replaced with a literal product name. | `Spriječi {appName} da automatski ponovno preuzme ove datoteke` |
| medium | hr | `BulkMediaMovePreviewHelp` | `The preview lists registered media and book sidecars, missing sources, existing destinatio…` | `Pretpregled prikazuje evidentirane medijske i popratne datoteke knjiga, izvore koji nedost…` | The destination conflict blocks the batch; the translation says it stops a batch move. | `Pretpregled prikazuje registrirane medijske datoteke og pomoćne datoteke knjiga, izvore ko…` |
| medium | hr | `DeleteMatchedMediaTypeCloneLabel` | `Delete the matched {mediaType} clone as well` | `Izbriši i podudarnu kopiju u formatu {mediaType}` | “In the format” changes clone into a format copy; the source means a matching clone. | `Izbriši i podudarni klon {mediaType}` |
| medium | id | `MinimumFreeSpaceWhenImportingHelpText` | `Prevent import if it would leave less than this amount of disk space available` | `Mencegah impor jika akan meninggalkan kurang dari jumlah ruang disk yang tersedia` | The amount of space to preserve is omitted, making the condition unclear. | `Cegah impor jika ruang disk yang tersisa akan kurang dari jumlah ini` |
| medium | is | `BlocklistReleaseHelpText` | `Prevents Chaptarr from automatically grabbing these files again` | `Kemur í veg fyrir að Chaptarr sendi þessar skrár sjálfkrafa aftur í niðurhal` | “Send back into download” is awkward and does not clearly mean grabbing the files again. | `Kemur í veg fyrir að Chaptarr sæki þessar skrár sjálfkrafa aftur` |
| medium | is | `server.message.m8b41f6c44b16` | `Invalid folder type: {value0}. Valid values are 0 (Mixed), 1 (Audiobook), 2 (Ebook).` | `Ógild möppugerð: {value0}. Gild gildi eru 0 (blandað), 1 (hljóðbækur) og 2 (rafbækur).` | The singular folder type values are translated as plural book types. | `Ógild möppugerð: {value0}. Gild gildi eru 0 (blandað), 1 (hljóðbók) og 2 (rafbók).` |
| medium | it | `QualityCriteriaCutoffUnmetOnly` | `Cutoff Unmet Only` | `Solo sotto la soglia di qualità` | Says only below the quality threshold, omitting the unmet-cutoff condition. | `Solo quando la soglia non è raggiunta` |
| medium | ja | `FutureDays` | `Future Days` | `未来の日数` | Means “number of future days,” not the title “Future Days.” | `未来の日々` |
| medium | ko | `FileNameTokens` | `File Name Tokens` | `파일 이름 Tokens` | “Tokens” is left in English despite a clear Korean equivalent. | `파일 이름 토큰` |
| medium | ko | `QualityCriteriaAllowUpgradesHelpText` | `Allow upgrading to higher quality when this criteria matches` | `이 표준 일치 시 높은 품질로 업그레이드 할 수 있습니다.` | Uses “standard” instead of “criterion,” changing the condition’s meaning. | `이 기준이 일치하면 더 높은 품질로 업그레이드할 수 있습니다.` |
| medium | ko | `ReplaceIllegalCharacters` | `Replace Illegal Characters` | `불법 문자 교체` | “불법” means illegal in the criminal sense, not invalid or disallowed characters. | `잘못된 문자 바꾸기` |
| medium | ko | `ShowName` | `Show Name` | `프로그램 이름` | “프로그램 이름” means “program name,” not “Show Name.” | `이름 표시` |
| medium | ms | `DoNotBlocklist` | `Do not Blocklist` | `Jangan sekat` | This means “do not block,” rather than “do not add to the blocklist.” | `Jangan masukkan ke senarai sekatan` |
| medium | nl | `BlocklistAndSearchMultipleHint` | `Start searches for replacements after blocklisting` | `Zoekopdrachten voor vervangers starten na het blokkeren van de lijst` | “blokkeren van de lijst” means blocking the list, not blocklisting items. | `Zoekopdrachten naar vervangers starten na het toevoegen aan de blokkeerlijst` |
| medium | pt | `SkipPartsAndSetsBook` | `Skip part books and sets` | `Ignorar livros em partes e conjuntos` | “Livros em partes” suggests books divided into parts, not part-books. | `Ignorar livros de partes e coleções` |
| medium | pt_BR | `FilterNotInLast` | `not in the last` | `Não no último` | “Não no último” is an unnatural, incomplete rendering of this filter fragment. | `fora dos últimos` |
| medium | pt_BR | `SkipPartsAndSetsBook` | `Skip part books and sets` | `Pular livros de partes e conjuntos` | “Livros de partes” is unclear and does not convey part-books. | `Pular livros de partes e coleções` |
| medium | ro | `BypassIfAboveCustomFormatScore` | `Bypass if Above Custom Format Score` | `Omite așteptarea dacă scorul depășește minimul` | The translation omits the custom format score threshold and instead refers to a minimum. | `Omite dacă scorul formatului personalizat depășește pragul` |
| medium | sv | `UnableToAddANewMetadataProfilePleaseTryAgain` | `Unable to add a new metadata profile, please try again.` | `Det gick inte att lägga till en ny kvalitetsprofil. Försök igen.` | “Kvalitetsprofil” means quality profile; the source says metadata profile. | `Det gick inte att lägga till en ny metadataprofil. Försök igen.` |
| medium | th | `IndexerDownloadClientHealthCheckMessage` | `Indexers with invalid download clients: {0}.` | `แหล่งค้นหาที่ใช้ดาวน์โหลดไคลเอนต์ไม่ถูกต้อง: {0}` | The translation suggests download clients are used by indexers; the source says they are invalid clients associated with them. | `แหล่งค้นหาที่มีไคลเอนต์ดาวน์โหลดไม่ถูกต้อง: {0}` |
| medium | th | `UnableToAddANewMetadataProfilePleaseTryAgain` | `Unable to add a new metadata profile, please try again.` | `ไม่สามารถเพิ่มโปรไฟล์คุณภาพใหม่ได้โปรดลองอีกครั้ง` | “โปรไฟล์คุณภาพ” means quality profile; the source says metadata profile. | `ไม่สามารถเพิ่มโปรไฟล์เมทาดาทาใหม่ได้ โปรดลองอีกครั้ง` |
| medium | vi | `AudiobookConversionTagModeHelpText` | `Preserve stays as true as possible to the original tags. Clean writes Chaptarr's matched m…` | `Chế độ Preserve giữ nguyên thẻ gốc càng nhiều càng tốt. Chế độ Clean ghi siêu dữ liệu khớp…` | Says the tag decisions can be inspected after a failed conversion is retained, but omits inspecting the original tags in that context. | `Chế độ Preserve giữ nguyên thẻ gốc sát nhất có thể. Chế độ Clean ghi siêu dữ liệu Chaptarr…` |
| medium | vi | `NarratorDetailsSeriesBooksNarrated` | `{count} books narrated` | `{count} sách được đọc` | The translation omits the narrator as the subject of “narrated.” | `Đã thuyết minh {count} sách` |
| medium | vi | `RemotePathMappingTraditionalHostHint` | `Traditional mapping by host` | `Ánh xạ truyền thống theo máy chủ` | “Máy chủ” means server, while “host” here refers to a host name. | `Ánh xạ truyền thống theo tên máy chủ` |
| medium | vi | `SettingsBackupProxiesLabel` | `Proxy settings` | `Thiết lập ủy nhiệm` | “Ủy nhiệm” is not the standard Vietnamese term for a network proxy. | `Cài đặt proxy` |
| medium | vi | `ShowBannersHelpText` | `Show banners instead of names` | `Hiện băng cờ thay vì tên` | “Băng cờ” means a flag or streamer, not banners in a UI. | `Hiện biểu ngữ thay vì tên` |
| medium | zh_TW | `DeleteFilesForAllMatchedBooksLabel` | `Delete files for all matched books` | `刪除所有符合書籍的檔案` | 「符合書籍」is ungrammatical here; it should describe books that matched. | `刪除所有符合條件的書籍檔案` |
| medium | zh_TW | `InteractiveSearchDramatizedTitle` | `Dramatized / full-cast audio` | `戲劇化/全卡司音訊` | 「全卡司音訊」does not convey a full-cast audiobook or performance. | `戲劇化／全員配音音訊` |
| medium | zh_TW | `MinimumPages` | `Minimum Pages` | `最小頁面` | 「最小頁面」means smallest page, not a minimum page count. | `最少頁數` |
| medium | zh_TW | `SelectReleaseGroup` | `Select Release Group` | `選擇放行群組` | 「放行群組」means an approval or release group, not a media release group. | `選擇發行群組` |
| low | az | `QuickstartConnectionNotConfigured` | `Not configured` | `Quraşdırılmayıb` | “Quraşdırılmayıb” means “not installed,” rather than “not configured.” | `Konfiqurasiya edilməyib` |
| low | nl | `RSSSyncInterval` | `RSS Sync Interval` | `RSS Sync. Tussentijd` | “Tussentijd” is an unnatural term for a sync interval here. | `RSS-synchronisatie-interval` |
| low | sv | `CustomFilter` | `Custom Filter` | `Anpassade Filter` | The noun is incorrectly capitalized in Swedish sentence case. | `Anpassat filter` |
| low | zh_TW | `ReadTheWikiForMoreInformation` | `Read the Wiki for more information` | `讀取 Wiki 的更多信息` | 「讀取 Wiki」sounds like reading a file; the instruction is to consult the Wiki. | `請參閱 Wiki 以取得更多資訊` |

## Placeholders differ

A variable or tag does not match the english.

By locale: tr 52, he 42, el 40, th 34, ro 34, nb_NO 32, hr 32, pl 30, is 30, bg 30, uk 28, sv 22, sk 20, da 20, nl 19, ko 19, ru 18, cs 18, ja 17, pt 16, hi 16, vi 15, ar 15, it 14, de 6, id 3, zh_TW 2, zh_CN 1, pt_BR 1, fr 1, es 1

| Catalog | Key | English | Locales |
| --- | --- | --- | --- |
| `BookshelfCompatibility` | `DeleteRootFolderMessageText` | `Are you sure you want to delete the root folder '{name}'?` | ar, bg, cs, da, el, he, hi, hr +16 |
| `BookshelfCompatibility` | `DeleteConditionMessageText` | `Are you sure you want to delete condition '{name}'?` | ar, bg, cs, da, el, he, hi, hr +13 |
| `BookshelfCompatibility` | `DeleteMetadataProfileMessageText` | `Are you sure you want to delete the metadata profile '{name}'?` | ar, bg, da, el, he, hi, hr, is +12 |
| `BookshelfCompatibility` | `RequiredHelpText` | `This {0} condition must match for the custom format to apply.  Otherwise a single {0} matc…` | ar, bg, cs, da, he, hi, is, it +12 |
| `BookshelfCompatibility` | `DeleteCustomFormatMessageText` | `Are you sure you want to delete the custom format '{name}'?` | ar, bg, cs, da, el, he, hi, hr +11 |
| `Core` | `DeleteRootFolderMessageText` | `Are you sure you want to delete the root folder '{name}'?` | bg, cs, da, el, he, hr, is, it +11 |
| `BookshelfCompatibility` | `RemoveQueueItemConfirmation` | `Are you sure you want to remove '{sourceTitle}' from the queue?` | ar, bg, cs, el, he, hi, hr, is +10 |
| `BookshelfCompatibility` | `DeleteImportListMessageText` | `Are you sure you want to delete the list '{name}'?` | ar, bg, el, he, hi, hr, is, ja +9 |
| `BookshelfCompatibility` | `AddNewAuthorRootFolderHelpText` | `'{folder}' subfolder will be created automatically` | bg, da, el, he, hi, is, it, ja +8 |
| `BookshelfCompatibility` | `DeleteNotificationMessageText` | `Are you sure you want to delete the notification '{name}'?` | ar, bg, el, he, hi, hr, is, ja +8 |
| `BookshelfCompatibility` | `RemoveSelectedItemQueueMessageText` | `Are you sure you want to remove 1 item from the queue?` | ar, bg, cs, he, hi, hr, is, ja +8 |
| `Core` | `DeleteConditionMessageText` | `Are you sure you want to delete condition '{name}'?` | bg, cs, da, el, he, hr, is, nb_NO +8 |
| `BookshelfCompatibility` | `DeleteBackupMessageText` | `Are you sure you want to delete the backup '{name}'?` | ar, bg, el, he, hi, hr, is, ja +7 |
| `BookshelfCompatibility` | `DeleteDownloadClientMessageText` | `Are you sure you want to delete the download client '{name}'?` | ar, bg, el, he, hi, hr, is, ja +7 |
| `BookshelfCompatibility` | `DeleteIndexerMessageText` | `Are you sure you want to delete the indexer '{name}'?` | ar, bg, el, he, hi, hr, is, ja +7 |
| `BookshelfCompatibility` | `DeleteQualityProfileMessageText` | `Are you sure you want to delete the quality profile '{name}'?` | ar, bg, el, he, hi, hr, is, ja +7 |
| `Core` | `DeleteMetadataProfileMessageText` | `Are you sure you want to delete the metadata profile '{name}'?` | bg, da, el, he, hr, is, nb_NO, pl +7 |
| `Core` | `RequiredHelpText` | `This {0} condition must match for the custom format to apply.  Otherwise a single {0} matc…` | bg, cs, da, he, is, it, nl, pl +7 |
| `Core` | `DeleteCustomFormatMessageText` | `Are you sure you want to delete the custom format '{name}'?` | bg, cs, da, el, he, hr, is, nb_NO +6 |
| `Core` | `AddNewAuthorRootFolderHelpText` | `'{folder}' subfolder will be created automatically` | bg, da, el, he, is, it, nl, pl +5 |
| `Core` | `RemoveQueueItemConfirmation` | `Are you sure you want to remove '{sourceTitle}' from the queue?` | bg, cs, el, he, hr, is, nb_NO, nl +5 |
| `BookshelfCompatibility` | `RemoveSelectedItemsQueueMessageText` | `Are you sure you want to remove {0} items from the queue?` | ar, bg, cs, da, he, hi, is, ja +4 |
| `Core` | `DeleteImportListMessageText` | `Are you sure you want to delete the list '{name}'?` | bg, el, he, hr, is, nb_NO, nl, pl +4 |
| `Core` | `notification.body.missingValue` | `<missing>` | ar, de, es, fr, hi, id, ja, ko +4 |
| `BookshelfCompatibility` | `DeleteSelectedImportListsMessageText` | `Are you sure you want to delete {count} selected import list(s)?` | da, el, he, hr, it, ko, nb_NO, pl +3 |
| `Core` | `DeleteNotificationMessageText` | `Are you sure you want to delete the notification '{name}'?` | bg, el, he, hr, is, nb_NO, pl, ro +3 |
| `Core` | `RemoveSelectedItemQueueMessageText` | `Are you sure you want to remove 1 item from the queue?` | bg, cs, he, hr, is, nb_NO, pl, pt +3 |
| `BookshelfCompatibility` | `DeleteSelectedDownloadClientsMessageText` | `Are you sure you want to delete {count} selected download client(s)?` | da, el, he, hr, ko, nb_NO, pl, ro +2 |
| `BookshelfCompatibility` | `DeleteSelectedIndexersMessageText` | `Are you sure you want to delete {count} selected indexer(s)?` | da, el, he, hr, ko, nb_NO, pl, ro +2 |
| `BookshelfCompatibility` | `RemotePathMappingCheckFolderPermissions` | `Readarr can see but not access download directory {1}.  Likely permissions error.` | de, el, he, it, nl, pl, pt, ru +2 |
| `Core` | `DeleteBackupMessageText` | `Are you sure you want to delete the backup '{name}'?` | bg, el, he, hr, is, nb_NO, ro, sk +2 |
| `Core` | `DeleteDownloadClientMessageText` | `Are you sure you want to delete the download client '{name}'?` | bg, el, he, hr, is, nb_NO, ro, sk +2 |
| `Core` | `DeleteIndexerMessageText` | `Are you sure you want to delete the indexer '{name}'?` | bg, el, he, hr, is, nb_NO, ro, sk +2 |
| `Core` | `DeleteQualityProfileMessageText` | `Are you sure you want to delete the quality profile '{name}'?` | bg, el, he, hr, is, nb_NO, pl, sk +2 |
| `Core` | `DeleteSelectedImportListsMessageText` | `Are you sure you want to delete {count} selected import list(s)?` | da, el, he, hr, it, nb_NO, pl, ro +2 |
| `Core` | `DeleteSelectedDownloadClientsMessageText` | `Are you sure you want to delete {count} selected download client(s)?` | da, el, he, hr, nb_NO, pl, ro, th +1 |
| `Core` | `DeleteSelectedIndexersMessageText` | `Are you sure you want to delete {count} selected indexer(s)?` | da, el, he, hr, nb_NO, pl, ro, th +1 |
| `Core` | `RemotePathMappingCheckFolderPermissions` | `Chaptarr can see but not access download directory {1}.  Likely permissions error.` | el, he, it, nl, pl, pt, ru, tr +1 |
| `Core` | `RemoveSelectedItemsQueueMessageText` | `Are you sure you want to remove {0} items from the queue?` | bg, cs, da, he, is, nb_NO, ro, tr |
| `BookshelfCompatibility` | `CountDownloadClientsSelected` | `{selectedCount} download client(s) selected` | cs, de, el, pt, ru, tr, uk |
| `Core` | `CountDownloadClientsSelected` | `{selectedCount} download client(s) selected` | cs, el, nl, pt, ru, tr, uk |
| `BookshelfCompatibility` | `ApiKeyValidationHealthCheckMessage` | `Please update your API key to be at least {0} characters long. You can do this via setting…` | hr, ko, tr, uk |
| `BookshelfCompatibility` | `DownloadClientRemovesCompletedDownloadsHealthCheckMessage` | `Download client {0} is set to remove completed downloads. This can result in downloads bei…` | cs, de, ru, tr |
| `BookshelfCompatibility` | `RecycleBinUnableToWriteHealthCheck` | `Unable to write to configured recycling bin folder: {0}. Ensure this path exists and is wr…` | nl, ru, tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckFilesLocalWrongOSPath` | `Local download client {0} reported files in {1} but this is not a valid {2} path.  Review …` | he, it, tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckLocalWrongOSPath` | `Local download client {0} places downloads in {1} but this is not a valid {2} path.  Revie…` | he, it, tr |
| `Core` | `ApiKeyValidationHealthCheckMessage` | `Please update your API key to be at least {0} characters long. You can do this via setting…` | hr, tr, uk |
| `Core` | `DownloadClientRemovesCompletedDownloadsHealthCheckMessage` | `Download client {0} is set to remove completed downloads. This can result in downloads bei…` | cs, ru, tr |
| `Core` | `RecycleBinUnableToWriteHealthCheck` | `Unable to write to configured recycling bin folder: {0}. Ensure this path exists and is wr…` | nl, ru, tr |
| `Core` | `RemotePathMappingCheckFilesLocalWrongOSPath` | `Local download client {0} reported files in {1} but this is not a valid {2} path.  Review …` | he, it, tr |
| `Core` | `RemotePathMappingCheckLocalWrongOSPath` | `Local download client {0} places downloads in {1} but this is not a valid {2} path.  Revie…` | he, it, tr |
| `BookshelfCompatibility` | `AppUpdatedVersion` | `{appName} has been updated to version '{version}', in order to get the latest changes you'…` | el, zh_TW |
| `BookshelfCompatibility` | `CountIndexersSelected` | `{selectedCount} indexer(s) selected` | el, ro |
| `BookshelfCompatibility` | `DeleteBookFileMessageText` | `Are you sure you want to delete {0}?` | ru, uk |
| `Core` | `CountIndexersSelected` | `{selectedCount} indexer(s) selected` | el, ro |
| `Core` | `DeleteBookFileMessageText` | `Are you sure you want to delete {0}?` | ru, uk |
| `BookshelfCompatibility` | `20MinutesTwenty` | `20 Minutes: {0}` | id |
| `BookshelfCompatibility` | `CouldntFindAnyResultsForTerm` | `Couldn't find any results for '{0}'` | id |
| `BookshelfCompatibility` | `CountImportListsSelected` | `{selectedCount} import list(s) selected` | el |
| `BookshelfCompatibility` | `IncludeCustomFormatWhenRenamingHelpText` | `'Include in {Custom Formats} renaming format'` | ja |
| `BookshelfCompatibility` | `IndexerJackettAll` | `Indexers using the unsupported Jackett 'all' endpoint: {0}` | tr |
| `BookshelfCompatibility` | `ListWillRefreshEveryInterp` | `List will refresh every {0}` | de |
| `BookshelfCompatibility` | `NotificationStatusSingleClientHealthCheckMessage` | `Notifications unavailable due to failures: {0}` | nl |
| `BookshelfCompatibility` | `RemotePathMappingCheckBadDockerPath` | `You are using docker; download client {0} places downloads in {1} but this is not a valid …` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckDockerFolderMissing` | `You are using docker; download client {0} places downloads in {1} but this directory does …` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckDownloadPermissions` | `Readarr can see but not access downloaded book {0}.  Likely permissions error.` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckFileRemoved` | `File {0} was removed part way through processing.` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckFilesBadDockerPath` | `You are using docker; download client {0} reported files in {1} but this is not a valid {2…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckFilesGenericPermissions` | `Download client {0} reported files in {1} but Readarr cannot see this directory.  You may …` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckFilesWrongOSPath` | `Remote download client {0} reported files in {1} but this is not a valid {2} path.  Review…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckGenericPermissions` | `Download client {0} places downloads in {1} but Readarr cannot see this directory.  You ma…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckLocalFolderMissing` | `Remote download client {0} places downloads in {1} but this directory does not appear to e…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckRemoteDownloadClient` | `Remote download client {0} reported files in {1} but this directory does not appear to exi…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingCheckWrongOSPath` | `Remote download client {0} places downloads in {1} but this is not a valid {2} path.  Revi…` | tr |
| `BookshelfCompatibility` | `RemotePathMappingsInfo` | `Remote Path Mappings are very rarely required, if {app} and your download client are on th…` | tr |
| `BookshelfCompatibility` | `TheAuthorFolderAndAllOfItsContentWillBeDeleted` | `The author folder {0} and all of its content will be deleted.` | de |
| `Core` | `AppUpdatedVersion` | `{appName} has been updated to version '{version}', in order to get the latest changes you'…` | el |
| `Core` | `CountImportListsSelected` | `{selectedCount} import list(s) selected` | el |
| `Core` | `IndexerJackettAll` | `Indexers using the unsupported Jackett 'all' endpoint: {0}` | tr |
| `Core` | `NotificationStatusSingleClientHealthCheckMessage` | `Notifications unavailable due to failures: {0}` | nl |
| `Core` | `RemotePathMappingCheckBadDockerPath` | `You are using docker; download client {0} places downloads in {1} but this is not a valid …` | tr |
| `Core` | `RemotePathMappingCheckDockerFolderMissing` | `You are using docker; download client {0} places downloads in {1} but this directory does …` | tr |
| `Core` | `RemotePathMappingCheckDownloadPermissions` | `Chaptarr can see but not access downloaded book {0}.  Likely permissions error.` | tr |
| `Core` | `RemotePathMappingCheckFileRemoved` | `File {0} was removed part way through processing.` | tr |
| `Core` | `RemotePathMappingCheckFilesBadDockerPath` | `You are using docker; download client {0} reported files in {1} but this is not a valid {2…` | tr |
| `Core` | `RemotePathMappingCheckFilesGenericPermissions` | `Download client {0} reported files in {1} but Chaptarr cannot see this directory.  You may…` | tr |
| `Core` | `RemotePathMappingCheckFilesWrongOSPath` | `Remote download client {0} reported files in {1} but this is not a valid {2} path.  Review…` | tr |
| `Core` | `RemotePathMappingCheckGenericPermissions` | `Download client {0} places downloads in {1} but Chaptarr cannot see this directory.  You m…` | tr |
| `Core` | `RemotePathMappingCheckLocalFolderMissing` | `Remote download client {0} places downloads in {1} but this directory does not appear to e…` | tr |
| `Core` | `RemotePathMappingCheckRemoteDownloadClient` | `Remote download client {0} reported files in {1} but this directory does not appear to exi…` | tr |
| `Core` | `RemotePathMappingCheckWrongOSPath` | `Remote download client {0} places downloads in {1} but this is not a valid {2} path.  Revi…` | tr |
| `Core` | `RemotePathMappingsInfo` | `Remote Path Mappings are very rarely required. Use them only when a download client report…` | tr |

## Missing

No translation; users see english.

By locale: bs 1,301, et 1,296, ta 1,285, lt 1,285, lv 1,281, bn 1,279, sr 1,274, fa 1,273, id 1,149, nb_NO 1,117, sk 1,092, hr 1,066, da 664, ro 639, th 635, is 635, hi 607, ja 606, ar 604, vi 599, he 595, bg 590, pl 577, nl 564, cs 534, ko 477, sv 439, tr 427, uk 422, it 409, ru 397, pt 343, el 272, hu 219, fi 179, ca 178, zh_CN 144, fr 144, de 144, pt_BR 142, es 142, ms 82, es_MX 69, az 47, uz 42, kk 36, zh_TW 6

| Catalog | Key | English | Locales |
| --- | --- | --- | --- |
| `BookshelfCompatibility` | `AdditionalMetadataSources` | `Additional Metadata Sources` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AdditionalMetadataSourcesEnvironmentOverride` | `BOOKSHELF_METADATA_SOURCES is set to a custom value. This environment setting controls the…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AdditionalMetadataSourcesHelpText` | `Select the catalogs Bookshelf should search alongside its primary metadata provider. Libra…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `Adopt` | `Adopt` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AdoptExistingTorrent` | `Adopt Existing Torrent` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AdoptExistingTorrentMessageText` | `{0} Bookshelf can track this torrent and import its files when the download is complete. D…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AndMoreMoveFiles` | `{count} more files included.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ApifyGoodreadsActor` | `Apify Goodreads-compatible Actor ID` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ApifyGoodreadsInputTemplate` | `Apify Actor Input Template` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ApifyGoodreadsInputTemplateHelpText` | `Use valid JSON and include {{query}} where the search query belongs. Leave blank for the d…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ApifyGoodreadsSourceHelp` | `Search using the Apify Actor configured below. Actor compute or results may be chargeable;…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ApifyToken` | `Apify API Token` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AudiobookPath` | `Audiobook Path` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `Audiobooks` | `audiobooks` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AuthorFormatPathHelpText` | `Optional author folder inside a configured Root Folder. Leave empty to use Path. Future im…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AuthorMediaMoveRequestFailed` | `The move request could not be completed.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AutoInitializeFormatSpecificAuthorPaths` | `Automatically initialize format-specific author paths` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AutoInitializeFormatSpecificAuthorPathsHelpText` | `Use the configured ebook and audiobook roots for new authors. Existing author paths and fi…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BookLoreBaseUrlHelpText` | `Base URL of your BookLore server, such as http://booklore:6060.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BookLorePasswordHelpText` | `Password for the BookLore account. New imports are uploaded to BookLore BookDrop for revie…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BookLoreUsernameHelpText` | `BookLore account with permission to upload files.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMove` | `Move selected media…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveAdminHelp` | `The move endpoints require the instance's administrator API key. BookshelfNG has no in-app…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveButtonTooltip` | `Move one format for selected authors. Preview destinations, included files, missing source…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveDatabaseHelp` | `Only files recorded in this instance's database move. This does not merge another instance…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveDestinationRoot` | `Destination root folder` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveDetailsHelp` | `The move includes registered files for the chosen format and book-level sidecars. Untracke…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveDetailsTitle` | `What moves and what happens if a move stops` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveFailureHelp` | `The background move is sequential, not transactional. If storage fails, completed files an…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveFormat` | `Media format` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveIntro` | `The existing author folder name is preserved beneath the destination root. Review every de…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveLimitHelp` | `A batch can include up to 1,000 authors. Clear some selections and move them in another ba…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMovePreview` | `Preview bulk move` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMovePreviewHelp` | `The preview lists registered media and book sidecars, missing sources, existing destinatio…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveQueued` | `Bulk move queued as command {commandId}. Track its progress in Activity → Queue.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveStart` | `Move selected files` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveSummary` | `{authors} authors · {media} {format} · {sidecars} sidecars` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `BulkMediaMoveTitle` | `Move selected {format}` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ClearApifyGoodreadsActorHelpText` | `Clear the saved Actor ID when you save settings.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ClearSavedMetadataKeyHelpText` | `Clear this saved credential when you save settings.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `DownloadEncryptedBackup` | `Download Encrypted Backup` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EbookPath` | `Ebook Path` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `Ebooks` | `ebooks` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionAbridged` | `Abridged` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionAbridgement` | `Abridgement` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionCatalog` | `Editions and Narrations` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionCatalogEmpty` | `No other editions are known for this book.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionCatalogFailed` | `The edition list could not be loaded.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionCatalogHelp` | `Every known edition of this book. Details the metadata does not state are shown as not pro…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionFullCast` | `Full cast` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionNarrators` | `Narrators` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionNotProvided` | `Not provided` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionOwned` | `Have a file` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionProduction` | `Production` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionSelected` | `Selected` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionSolo` | `Single narrator` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EditionUnabridged` | `Unabridged` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EncryptedBackupPassphraseHelpText` | `Use at least 16 characters. This passphrase encrypts your backup and is required to restor…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EncryptedBackupPassphraseMismatch` | `The passphrases do not match.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EncryptedBackupRestoreHelpText` | `Enter the passphrase used when this backup was created. The backup will be restored and Bo…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EnterToReplaceSavedKey` | `Enter a value to save or replace the key` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EuropeanaApiKey` | `Europeana API Key` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `EuropeanaSourceHelp` | `Search open cultural-heritage text records. A free Europeana API key is required.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ExportEncryptedBackup` | `Create Encrypted Backup` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `ExtraFileExtensions` | `Extra File Extensions` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `GoogleBooksApiKey` | `Google Books API Key` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `GoogleBooksSourceHelp` | `Search Google Books. A Google Books API key is required; results and artwork depend on Goo…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `GutendexSourceHelp` | `Search Project Gutenberg's literature catalog. No API key is required.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `HardcoverApiAccess` | `Hardcover API Access` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `HardcoverApiToken` | `Hardcover API Token` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `HardcoverApiTokenHelpText` | `Used by native Hardcover metadata mode and optional Hardcover catalog searches. It is stor…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `HardcoverCatalogSourceHelp` | `Search Hardcover as one selectable catalog. Requires the Hardcover API token below and wor…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `InteractiveSearchFailed` | `Unable to load search results. Try again later.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `InteractiveSearchModalHeaderSeriesAuthor` | `Series Pack Search - {seriesTitle} by {authorName}` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `InternetArchiveSourceHelp` | `Search public Internet Archive text records. Metadata and artwork vary by item.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `LoadingMovePreview` | `Checking files and destination…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `LocSourceHelp` | `Search the public Library of Congress catalog. Requests are paced to reduce rate limiting.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveAdminHelp` | `The move endpoints require the instance's administrator API key. BookshelfNG has no in-app…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveButtonTooltip` | `Preview and move this author's tracked files for this format. Registered book sidecars fol…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveCopySpaceHelpText` | `About {required} must be copied. Available space: {available}.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveDialogHelp` | `Only files recorded by this instance are included. The preview shows each source and desti…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveFailureHelp` | `Moves run in the background, one file at a time. If storage fails, completed file moves an…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveFailureTitle` | `If the move stops` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveQueued` | `Move queued as command {commandId}. Track its progress in Activity → Queue.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveStatusalreadyAtDestination` | `At destination` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveStatusconflict` | `Conflict` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveStatusmissing` | `Missing` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MediaMoveStatusready` | `Ready` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataApiCatalogSourceHelp` | `Search the configured Readarr-compatible metadata API (METADATA_URL, or the default Booksh…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataAuthorImageSourcePreference` | `Author image` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataCoverSourcePreference` | `Cover` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataDescriptionSourcePreference` | `Description` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataFieldSourcePreferences` | `Per-field source preferences` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataFieldSourcePreferencesHelpText` | `Combine catalogs by choosing a source for each field. Exact edition identifiers are used f…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataGenresSourcePreference` | `Genres` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataLanguageSourcePreference` | `Language` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataPageCountSourcePreference` | `Page count` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataProviderCredentialEnvironmentOverride` | `This value is supplied by the deployment environment and cannot be changed here.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataProviderKeySaved` | `A credential is saved. Its value is hidden.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataPublisherSourcePreference` | `Publisher` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataReleaseDateSourcePreference` | `Release date` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MetadataTitleSourcePreference` | `Title` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MinimumAutoImportTitleMatch` | `Minimum Auto-Import Title Match (%)` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MinimumAutoImportTitleMatchHelpText` | `Higher values are stricter. Increase this if similar titles by the same author are being m…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MissingFiles` | `missing sources` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveAudiobookFiles` | `Move audiobook files ({count})` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveEbookFiles` | `Move ebook files ({count})` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveExistingAudiobooks` | `Move existing audiobooks…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveExistingEbooks` | `Move existing ebooks…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveExistingMediaTitle` | `Move existing {format}` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveExtraFilesOnRename` | `Move Extra Files on Rename` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveExtraFilesOnRenameHelpText` | `Move files with the configured extra-file extensions when a renamed book folder no longer …` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveFrom` | `From` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `MoveTotalSize` | `Total size` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NarratedBy` | `Narrated by {0}` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `Narrator` | `Narrator` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NdlSourceHelp` | `Search Japanese NDL and participating-library records. This source provides metadata only;…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NewAuthorAudiobookRootFolderPath` | `New Author Audiobook Root Folder` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NewAuthorAudiobookRootFolderPathHelpText` | `New authors use this root for their audiobook paths.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NewAuthorEbookRootFolderPath` | `New Author Ebook Root Folder` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `NewAuthorEbookRootFolderPathHelpText` | `New authors use this root for their default and ebook paths.` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `OpenLibraryContactEmail` | `Open Library Contact Email` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `OpenLibrarySourceHelp` | `Search Open Library works and editions. Results retain Open Library IDs for later book and…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `Passphrase` | `Passphrase` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `PreferredEditionTerms` | `Preferred Edition Terms` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `PreferredEditionTermsHelpText` | `Rank edition title, format, or publisher terms from strongest to weakest. Use one weight a…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `PreferredSeries` | `Preferred Series` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `PreferredSeriesHelpText` | `List preferred series names in order, separated by commas or lines. A matching series is c…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `PrimaryMetadataProvider` | `Primary Metadata Provider` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `RetryUnmappedFiles` | `Retry unmapped files` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `RuntimeCatalogSources` | `Runtime Catalog Sources` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `RuntimeCatalogSourcesHelpText` | `Choose exactly which catalogs Bookshelf searches for book discovery, ISBN, and import look…` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `SearchAsYouType` | `Search as you type` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `SearchSeriesPack` | `Search for a series pack` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `SidecarFiles` | `sidecar files` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `UseSelectedMetadataSource` | `Use the selected book's source` | ar, bg, bn, bs, ca, cs, da, de +33 |
| `BookshelfCompatibility` | `AddNewAuthor` | `Add New Author` | ar, bg, bn, bs, cs, da, de, el +28 |
| `BookshelfCompatibility` | `AddNewBook` | `Add New Book` | ar, bg, bn, bs, cs, da, de, el +28 |
| `Core` | `AuthOidc` | `OpenID Connect (SSO)` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `AuthPlex` | `Plex` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `Discord` | `Discord` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `DonationsKofiLabel` | `Ko-fi` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `Europeana` | `Europeana` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `GoogleBooks` | `Google Books` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `GraphicAudio` | `Graphic Audio` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `InternetArchive` | `Internet Archive` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `MyAnonaMouseStatus` | `MyAnonaMouse {status}` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `OpenLibrary` | `Open Library` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `Reddit` | `Reddit` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `UMask` | `UMask` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `provider.field.f49960de5880e` | `localhost` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `provider.option.o745833c910da` | `Emby` | az, bg, bn, bs, ca, cs, da, el +27 |
| `Core` | `provider.option.o8e03b3c29d2b` | `Jellyfin` | az, bg, bn, bs, ca, cs, da, el +27 |
| `BookshelfCompatibility` | `InteractiveSearchModalHeaderBookAuthor` | `Interactive Search - {bookTitle} by {authorName}` | ar, bg, bn, bs, cs, da, el, et +26 |
| `Core` | `provider.field.f1bb2b1610fc9` | `UseSsl` | az, bg, bn, bs, cs, da, el, es_MX +26 |
| `Core` | `provider.field.f39e9193cf08e` | `UrlBase` | az, bg, bn, bs, cs, da, el, es_MX +26 |
| `BookshelfCompatibility` | `AuthorProgressBarText` | `{availableBookCount} / {bookCount} (Total: {totalBookCount}, Files: {bookFileCount})` | ar, bg, bn, bs, cs, da, el, et +25 |
| `BookshelfCompatibility` | `BookProgressBarText` | `{bookCount} / {totalBookCount} (Files: {bookFileCount})` | ar, bg, bn, bs, cs, da, el, et +25 |
| `BookshelfCompatibility` | `OnAuthorAdded` | `On Author Added` | ar, bg, bn, bs, cs, da, el, et +25 |
| `BookshelfCompatibility` | `OnAuthorAddedHelpText` | `On Author Added` | ar, bg, bn, bs, cs, da, el, et +25 |
| `BookshelfCompatibility` | `SelectBook` | `Select Book` | ar, bg, bn, bs, cs, da, el, et +25 |
| `BookshelfCompatibility` | `SelectEdition` | `Select Edition` | ar, bg, bn, bs, cs, da, el, et +25 |
| `Core` | `SettingsRestoreFileOption` | `{name} ({kb} KB)` | az, bg, bn, bs, ca, cs, da, el +25 |
| `Core` | `ui.book.searchOtherFormat` | `Search Other Format` | ar, az, bg, bn, cs, da, de, es +25 |
| `Core` | `ui.book.searchOtherFormatAutomationMessage` | `Chaptarr will use its normal automated search for matching books. Existing quality profile…` | ar, az, bg, bn, cs, da, de, es +25 |
| `Core` | `ui.book.searchOtherFormatConfirmMessage` | `Search for the corresponding ebook or audiobook for {0} selected books?` | ar, az, bg, bn, cs, da, de, es +25 |
| `Core` | `ui.book.searchOtherFormatNoMatches` | `No corresponding books were queued. {0} selected books had no unique, tracked counterpart.` | ar, az, bg, bn, cs, da, de, es +25 |
| `Core` | `ui.book.searchOtherFormatStartError` | `Chaptarr could not start the other-format search. No search was queued. Check your connect…` | ar, az, bg, bn, cs, da, de, es +25 |
| `Core` | `ui.book.searchOtherFormatSummary` | `Queued searches for {0} books. Skipped {1} without a unique, tracked counterpart.` | ar, az, bg, bn, cs, da, de, es +25 |
| `BookshelfCompatibility` | `Bookshelf` | `Bookshelf` | ar, bg, bn, bs, cs, da, el, et +24 |
| `BookshelfCompatibility` | `BypassIfHighestQualityHelpText` | `Bypass delay when release has the highest enabled quality in the quality profile` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `CalibreNotCalibreWeb` | `Readarr can interface with Calibre's Content Server.  It cannot use Calibre-Web, which is …` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `DataLatestBook` | `Monitor the latest book and future books` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `DataListMonitorSpecificBook` | `Monitor authors, but only monitor books explicitly included in the list` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `DataNewBooks` | `Monitor new books released after the newest existing book` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `DeleteFormat` | `Delete Format` | ar, bg, bn, bs, cs, da, el, et +24 |
| `BookshelfCompatibility` | `IgnoredMetaHelpText` | `Books will be ignored if they contains one or more of terms (case insensitive)` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `ImportListSpecificSettings` | `Import List Specific Settings` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `LoadingEditionsFailed` | `Loading editions failed` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `MassBookSearchWarning` | `Are you sure you want to perform mass book search for {0} books?` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `MonitorBookExistingOnlyWarning` | `This is a one off adjustment of the monitored setting for each book.  Use the option under…` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `MonitoringOptionsHelpText` | `Which books should be monitored after the author is added (one-time adjustment)` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `OnAuthorDelete` | `On Author Delete` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `OnAuthorDeleteHelpText` | `On Author Delete` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `OnBookDelete` | `On Book Delete` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `OnBookDeleteHelpText` | `On Book Delete` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `OnBookTagUpdate` | `On Book Tag Update` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `SetReadarrTags` | `Set Readarr Tags` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `ShouldMonitorExistingHelpText` | `Automatically monitor books on this list which are already in Readarr` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `TagsSettingsSummary` | `Manage author, profile, restriction, and notification tags` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `TheFollowingFilesWillBeDeleted` | `The following files will be deleted:` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `BookshelfCompatibility` | `WriteMetadataTags` | `Write Metadata Tags` | ar, bg, bn, bs, cs, da, et, fa +24 |
| `Core` | `NamingTokenNarratorNameExample` | `Alice Reader + Bob Voice` | az, bg, bn, bs, ca, cs, da, el +24 |
| `Core` | `NamingTokenNarratorsExample` | `Alice Reader, Bob Voice` | az, bg, bn, bs, ca, cs, da, el +24 |
| `BookshelfCompatibility` | `AuthorIndex` | `Author Index` | ar, bg, bn, bs, cs, da, et, fa +23 |
| `BookshelfCompatibility` | `BookEditor` | `Book Editor` | ar, bg, bn, bs, cs, da, et, fa +23 |
| `BookshelfCompatibility` | `BookIndex` | `Book Index` | ar, bg, bn, bs, cs, da, et, fa +23 |
| `BookshelfCompatibility` | `BookList` | `Book List` | ar, bg, bn, bs, cs, da, et, fa +23 |
| `BookshelfCompatibility` | `CalibreContentServerText` | `Using a Calibre Content Server (not Calibre Web) allows Readarr to add books to your Calib…` | ar, bg, bn, bs, cs, da, et, fa +23 |
| `BookshelfCompatibility` | `CalibreSettings` | `Calibre Settings` | ar, bg, bn, bs, cs, da, et, fa +23 |

1,226 more strings are in `fix-list.json`.

## Left in English or wrong script

Identical to english, or no characters of the language's script; check, some are names.

By locale: zh_TW 2, zh_CN 2, vi 2, sv 2, pt_BR 2, ko 2, ja 2, id 2, hi 2, fr 2, es 2, de 2, ar 2, uk 1, th 1, ru 1, he 1

| Catalog | Key | English | Locales |
| --- | --- | --- | --- |
| `Core` | `provider.field.f49b40e588f3d5` | `Optional FlareSolverr /v1 endpoint. Direct requests run first; origin-scoped cookies follo…` | ar, de, es, fr, hi, id, ja, ko +4 |
| `Core` | `provider.field.f58976fe1396bf` | `Optional. Add one catalog\|URL or mirror\|URL template per line. Put {query} where the enc…` | ar, de, es, fr, hi, id, ja, ko +4 |
| `Core` | `MIA` | `Page not found` | he, ru, th, uk |
| `BookshelfCompatibility` | `CalibreOutputFormat` | `Calibre output format` | sv |
| `Core` | `CalibreOutputFormat` | `Calibre output format` | sv |

## Suspiciously long

Far longer than the english.

By locale: fi 2

| Catalog | Key | English | Locales |
| --- | --- | --- | --- |
| `BookshelfCompatibility` | `ListsSettingsSummary` | `Import Lists` | fi |
| `Core` | `ListsSettingsSummary` | `Import Lists` | fi |
