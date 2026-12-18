#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>
#include <signal.h>
#include <unistd.h>

// Nativní okno je oddělené od Go serveru. I při jeho zamrznutí může
// uživatel zavřít aplikaci nebo vynutit ukončení podřízeného procesu.
@interface InstallerDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate>
@property (strong) NSWindow *window;
@property (strong) WKWebView *webView;
@property (strong) NSTask *backend;
@property (strong) NSMutableData *startup;
@property (strong) NSURL *localURL;
@property BOOL allowQuit;
@end

@implementation InstallerDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    NSMenu *bar = [NSMenu new];
    NSMenuItem *appItem = [NSMenuItem new];
    [bar addItem:appItem];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"SG1 Installer"];
    [menu addItemWithTitle:@"Quit SG1 Installer" action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *force = [menu addItemWithTitle:@"Force Quit Installer…" action:@selector(forceQuit:) keyEquivalent:@"q"];
    force.target = self;
    force.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagOption;
    appItem.submenu = menu;
    NSApp.mainMenu = bar;

    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 1080, 820)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"SG1 Spoken Messages Installer";
    self.window.minSize = NSMakeSize(560, 480);
    self.window.delegate = self;
    WKWebViewConfiguration *config = [WKWebViewConfiguration new];
    config.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];
    self.webView = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:config];
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.webView.navigationDelegate = self;
    self.webView.UIDelegate = self;
    self.window.contentView = self.webView;
    [self.webView loadHTMLString:@"<body style='background:#0a1119;color:white;font:16px system-ui;padding:32px'>Starting SG1 Installer…</body>" baseURL:nil];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    [self startBackend];
}

- (void)startBackend {
    self.startup = [NSMutableData new];
    self.backend = [NSTask new];
    self.backend.executableURL = [[NSBundle mainBundle].executableURL.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"sg1-server"];
    NSMutableDictionary *environment = [NSProcessInfo.processInfo.environment mutableCopy];
    environment[@"SG1_DESKTOP_NO_BROWSER"] = @"1";
    environment[@"SG1_DESKTOP_PARENT_PID"] = [NSString stringWithFormat:@"%d", getpid()];
    self.backend.environment = environment;
    NSPipe *output = [NSPipe pipe];
    self.backend.standardOutput = output;
    self.backend.standardError = [NSFileHandle fileHandleWithNullDevice];
    __weak InstallerDelegate *weak = self;
    output.fileHandleForReading.readabilityHandler = ^(NSFileHandle *handle) {
        NSData *bytes = handle.availableData;
        if (bytes.length == 0) { handle.readabilityHandler = nil; return; }
        dispatch_async(dispatch_get_main_queue(), ^{
            InstallerDelegate *strong = weak;
            if (!strong || strong.localURL) return;
            [strong.startup appendData:bytes];
            NSString *text = [[NSString alloc] initWithData:strong.startup encoding:NSUTF8StringEncoding];
            NSRange newline = [text rangeOfString:@"\n"];
            if (newline.location == NSNotFound) return;
            NSURL *url = [NSURL URLWithString:[text substringToIndex:newline.location]];
            if (![url.scheme isEqual:@"http"] || ![url.host isEqual:@"127.0.0.1"] || !url.port) {
                [strong showFailure:@"The local installer could not start."];
                return;
            }
            strong.localURL = url;
            [strong.webView loadRequest:[NSURLRequest requestWithURL:url]];
        });
    };
    self.backend.terminationHandler = ^(NSTask *task) {
        output.fileHandleForReading.readabilityHandler = nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            InstallerDelegate *strong = weak;
            if (!strong || strong.allowQuit) return;
            if (task.terminationStatus != 0) {
                [strong showFailure:@"The installer process stopped. Reopen the application and inspect the gate."];
            } else {
                strong.allowQuit = YES;
                [NSApp terminate:nil];
            }
        });
    };
    NSError *error = nil;
    if (![self.backend launchAndReturnError:&error]) [self showFailure:error.localizedDescription];
}

- (void)showFailure:(NSString *)message {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"SG1 Installer";
    alert.informativeText = message ?: @"The installer could not start.";
    [alert runModal];
    self.allowQuit = YES;
    [NSApp terminate:nil];
}

- (BOOL)windowShouldClose:(NSWindow *)sender {
    [NSApp terminate:nil];
    return NO;
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }

- (BOOL)checkIdle {
    if (!self.backend.isRunning) return YES;
    if (!self.localURL) return NO;
    NSURL *api = [NSURL URLWithString:@"api" relativeToURL:self.localURL];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:api cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:1.0];
    request.HTTPMethod = @"POST";
    [request setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    [request setValue:[NSString stringWithFormat:@"http://%@:%@",self.localURL.host,self.localURL.port] forHTTPHeaderField:@"Origin"];
    request.HTTPBody = [@"{\"action\":\"status\"}" dataUsingEncoding:NSUTF8StringEncoding];
    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block BOOL idle = NO;
    NSURLSessionConfiguration *configuration = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    configuration.timeoutIntervalForRequest = 1.0;
    configuration.timeoutIntervalForResource = 1.0;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration];
    [[session dataTaskWithRequest:request completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        if (data && !error) {
            NSDictionary *result = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
            NSString *state = result[@"report"][@"state"];
            idle = state && ![state isEqual:@"running"];
        }
        dispatch_semaphore_signal(sem);
    }] resume];
    long completed = dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.2*NSEC_PER_SEC)));
    [session invalidateAndCancel];
    return completed == 0 && idle;
}

- (BOOL)confirmForce {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"Quit installer?";
    alert.informativeText = @"An operation may still be running on the gate. If it was interrupted, use Recover after reopening the installer.";
    [alert addButtonWithTitle:@"Keep open"];
    [alert addButtonWithTitle:@"Quit anyway"];
    return [alert runModal] == NSAlertSecondButtonReturn;
}

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (self.allowQuit || [self checkIdle] || [self confirmForce]) {
        self.allowQuit = YES;
        return NSTerminateNow;
    }
    return NSTerminateCancel;
}

- (void)forceQuit:(id)sender {
    if ([self confirmForce]) {
        self.allowQuit = YES;
        [NSApp terminate:nil];
    }
}

- (void)applicationWillTerminate:(NSNotification *)note {
    self.allowQuit = YES;
    if (self.backend.isRunning) {
        [self.backend terminate];
        for (int i=0; i<10 && self.backend.isRunning; i++) usleep(100000);
        if (self.backend.isRunning) kill(self.backend.processIdentifier, SIGKILL);
    }
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    NSURL *url = action.request.URL;
    BOOL allowed = self.localURL && [url.scheme isEqual:self.localURL.scheme] &&
        [url.host isEqual:self.localURL.host] && [url.port isEqual:self.localURL.port] &&
        [url.path hasPrefix:self.localURL.path];
    handler(allowed || [url.absoluteString isEqual:@"about:blank"] ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

- (void)webView:(WKWebView *)webView runJavaScriptConfirmPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))completionHandler {
    NSAlert *alert = [NSAlert new];
    alert.messageText = message;
    [alert addButtonWithTitle:@"Quit anyway"];
    [alert addButtonWithTitle:@"Cancel"];
    [alert beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        completionHandler(result == NSAlertFirstButtonReturn);
    }];
}

// Přirozený dialog Macu pro input type=file (soukromý SSH klíč).
- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completionHandler {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseFiles = YES;
    panel.canChooseDirectories = NO;
    panel.allowsMultipleSelection = NO;
    panel.showsHiddenFiles = YES;
    NSURL *ssh = [NSHomeDirectory() length] ? [NSURL fileURLWithPath:[NSHomeDirectory() stringByAppendingPathComponent:@".ssh"]] : nil;
    if (ssh && [[NSFileManager defaultManager] fileExistsAtPath:ssh.path]) panel.directoryURL = ssh;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        completionHandler(result == NSModalResponseOK ? panel.URLs : nil);
    }];
}

@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        InstallerDelegate *delegate = [InstallerDelegate new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
